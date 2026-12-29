# GIS Cartography · v3.1

在 Antigravity 中用自然语言制作专题地图，也可以直接运行 Python 命令。输入栅格、Excel 或行政区边界，即可生成地图、统计表和核验报告。常规制图无需打开 ArcGIS 或连接 MCP。

![模拟高程栅格与十个监测站的降雨量叠加图](examples/preview/stations.png)

上图使用仓库自带的[模拟数据](examples/input)。颜色表示高程，圆点大小表示监测站降雨量，斜线表示缺测或被掩膜的区域。示例不代表真实测量结果。

## 能做什么

| 任务 | 处理方式 | 核对内容 |
|---|---|---|
| 栅格叠加监测站 | 按经纬度或 X/Y 定位，逐点提取像元值，按指标绘制圆点 | 坐标基准、越界、缺测、重合及申报区划 |
| 行政区专题图 | 按唯一代码关联 Excel 与面图层，按数值着色 | 重复代码、缺项、多余项、年份和有效行数 |
| 多期对比 | 对齐到首景格网，统一色带和分级，逐区统计 | 单位、共同有效范围、分级计数和差值方向 |
| 地形分析 | 从 DEM 计算坡度、坡向和山体阴影 | 水平投影单位、高程换算、NoData |
| 边界核验 | 按区划代码比较待检图与参考图，输出差异图层 | 名称、缺区、重叠、内环、对称差面积和离散 Hausdorff 距离 |
| 印刷审图 | 计算图心比例尺，检查标注和图框，生成灰度及三种色觉模拟 | 文字重叠、符号遮挡、缩印字号和有效 DPI |

**数据格式**包括 GeoTIFF、IMG、ASC、规则 NetCDF 网格、带配准信息的影像、Excel、UTF-8 CSV、GeoPackage、Shapefile 和 GeoJSON。无配准影像需要提供控制点和坐标系。

**边界来源**内置香港十八区（含海域）、美国本土相连 48 州及哥伦比亚特区、指定州的县界和欧洲 NUTS 统计区。其他地区可提供本地矢量文件，或按[数据源指南](references/guide.md)配置发布机构的直链或 ArcGIS REST 面图层。使用前核对版次、行政级别、适用比例尺和许可。

## 安装与启动

准备 Python 3.11–3.13 和中文字体。首次制图时，启动脚本会在用户缓存目录创建独立虚拟环境并从 PyPI 安装依赖。在线获取边界还需要 curl。中文缺字时，可将环境变量 `GIS_FONT` 设为可用中文字体文件的绝对路径。

在项目根目录执行以下命令，将 Skill 安装到当前项目。私有仓库需要账号具备读取权限。

```bash
git clone https://github.com/saskia-ava/gis-cartography.git .agents/skills/gis-cartography
cd .agents/skills/gis-cartography
python3 scripts/run.py --doctor
```

也可以把包含 [SKILL.md](SKILL.md) 的整个目录命名为 `gis-cartography`，放入 `~/.gemini/config/skills/` 供多个项目使用。两种安装方式选一种。Windows 可将命令里的 `python3` 换成 `py -3.12`。

`--doctor` 只检查运行环境。若首次检查显示 `qa_environment_ready` 为 `false`，运行下方示例即可触发依赖安装。

## 在 Antigravity 中使用

打开含数据的项目，说明要绘制的指标、时间、坐标基准、单位和输出要求。例如：

> /gis-cartography 用项目中的 DEM.tif 和监测站.xlsx 制作地形与降雨量专题图。高程单位为米，站点 X、Y 使用 EPSG:32650，降雨量单位为毫米。按站点所属区划核对研究区.gpkg，检查重合点和缺测值。按 180 毫米印刷宽度适配字号，严格审图，导出 PDF、600 DPI PNG、Excel 统计表和审图报告。

上面的坐标系只用于示范。实际任务请使用原始元数据确认的坐标系。多个工作表或指标均可能匹配时，请明确指定。

## 用仓库样例复现

以下命令在仓库根目录执行。每次运行都要指定一个尚不存在的输出目录，以保留原始数据和上次结果。

### 1. 高程与降雨量叠加

```bash
python3 scripts/run.py --engine python --raster examples/input/demo_1.tif --excel examples/input/stations.xlsx --point-crs EPSG:32650 --expect-rows 10 --zones examples/input/zones.gpkg --issuer 模拟区划 --version v3 --raster-issuer 模拟地形 --raster-version 第一期 --raster-unit m --legend "模拟降雨量（mm）" --raster-legend "模拟高程（m）" --title 山谷地形与监测站降雨量 --dpi 600 --strict --out maps/stations
```

查看 `maps/stations/statistics.xlsx` 的「点位取值」页，可逐行检查 10 个站点的原始坐标、降雨量、栅格取值、相交分区和匹配状态。

### 2. 两期对比与印刷校样

```bash
python3 scripts/run.py --engine python --raster examples/input/demo_1.tif examples/input/demo_2.tif --periods 基准期,对比期 --zones examples/input/zones.gpkg --issuer 模拟区划 --version v3 --raster-issuer 模拟地形 --raster-version 两期 --raster-unit m --raster-legend "模拟高程（m）" --classify jenks --classes 5 --title 山谷地形与分区统计 --print-width-mm 180 --fit-print --strict --out maps/series
```

![共享自然断点与分区界线的两期模拟高程对比图](examples/preview/series.png)

示例用 6,000 个分位样本估计共同自然断点。两期共有 375,797 个有效像元，`difference.tif` 按**对比期减基准期**计算，平均差值约为 +19.91 米。统计表列出 8 行分区统计和 10 行分级计数。

`--print-width-mm 180` 估算置入文档后的可读性，`--fit-print` 会提高 Python 图面的字号下限。PDF 保持原画布尺寸。请对照[灰度校样](examples/preview/gray.png)和实际投稿规范复核。

### 3. 按行政区代码关联 Excel

```bash
python3 scripts/run.py --engine python --zones examples/input/zones.gpkg --id id --name label --excel examples/input/districts.xlsx --table-id 区划代码 --value 数值 --legend 模拟得分 --title 四区指标对比 --issuer 模拟数据 --version v3 --strict --out maps/districts
```

## 如何判断结果能否使用

先看 `report.md` 和 `preview.png`，再检查 `report.json` 中的来源、处理参数、偏差和预警。位置信息和表格明细可能涉及敏感数据，分享前请检查成果目录。

| 状态 | 含义与处理 |
|---|---|
| MATCH | 已执行的检查满足条件。仍需确认数据时效、统计口径和发布要求 |
| REVIEW | 有待核对项。严格模式返回退出码 3，成果仅作工作稿 |
| FAIL | 边界核验未通过，退出码 2。查看 districts.csv 和可用的 issues.gpkg |
| ERROR | 输入或运行异常，退出码 1。按报告修正后换新目录重跑 |

**同源导出核对只能证明输入和输出的一致性。** 检验边界偏移要提供独立、同年、同级、同范围的参考数据与 `--candidate`。检验单景栅格配准误差可用 `--checkpoints` 和有依据的 `--max-check-px`，查看像元 RMSE 和最大偏差。自动核验不能证明法定界址或替代正式地图审核。

成图包含 `map.pdf`、`map.png`、`preview.png` 和 `proof/`。根据任务另有处理后的 GeoTIFF、Excel 统计表及 GeoPackage。交付前可复查清单内的文件是否发生变化。

```bash
python3 scripts/run.py --verify maps/series
```

## 进阶使用与验证

- [栅格和 Excel 工作流](references/raster.md)涵盖波段选择、表格关联、裁剪、重投影与地形分析。
- [制图验收与 CartoBridge 工具对照](references/quality.md)说明如何检索数据、筛选年份、审核图面和使用已连接的 MCP 工具。
- [双引擎指南](references/engines.md)说明 Windows 上如何使用已授权的 ArcGIS Pro 3.3+ 和可信模板输出可编辑 APRX。指定 `--engine arcpy` 时，原生工程失败会停止运行。
- 本版在 macOS 上通过 76 项自动化测试，使用 Python 引擎实际导出模拟地图。ArcGIS Pro 分支仅做了模拟测试，Windows 实机验证可运行 [check_pro.py](tests/check_pro.py)。

在已装好 [requirements.txt](requirements.txt) 依赖的 Python 环境中运行测试。

```bash
python3 -m unittest discover -s tests
```
