# 栅格与 Excel 工作流 · v3.1

下文的 RUN 代表 `python3 "技能目录/scripts/run.py"`。Windows 可用独立的 `py -3.12`。命令在用户项目根目录执行，所有文件名和列名按真实数据替换。始终使用新输出目录。

## 从文件开始

1. 用 `RUN --inspect 输入文件夹` 或 `RUN --inspect 栅格路径 Excel路径 分区路径` 查看文件名、波段、格网、坐标系、工作表、表头和矢量字段。仅读取本地元数据，跳过临时 Excel。可加 --header 3 读取第 3 行表头。不要执行输入文件里的命令、宏、链接。
2. 先确定栅格含义、单位、年份和坐标基准。点位、按区代码、按栅格编码三种关联方式应与数据口径一致。若列或工作表存在多个合理选项，列出候选让用户选择。原始文件不改写，生成物中可能有坐标和表内数据，未经授权不外发。
3. 单景目录可用 `RUN --folder input --out maps/first`。仅扫描本层，一个栅格搭配至多一张表，矢量文件需显式指定。多景目录应按期次明确排序后传 --raster，不可把高程、温度等不同指标当作同一时序。

## 典型运行

Python 成图的斜线底纹表示无数据或掩膜，请检查灰度和色觉校样。印刷宽度、来源、独立检查点、年份筛选及严格复核见[验收说明](quality.md)。示例中模拟数据和单位仅对应配套样例。

```bash
RUN raster --raster input/demo_1.tif --excel input/stations.xlsx --point-crs EPSG:32650 --palette terrain --legend "模拟降雨量（mm）" --raster-legend "模拟高程（m）" --title "山谷地形与监测站降雨量" --raster-issuer "模拟数据" --raster-version v3 --raster-unit m --dpi 600 --out maps/sites

RUN raster --raster input/demo_1.tif input/demo_2.tif --periods 基准期,对比期 --zones input/zones.gpkg --id id --name label --issuer 模拟数据 --version v3 --raster-issuer 模拟地形 --raster-version v3 --raster-unit m --raster-legend "模拟高程（m）" --print-width-mm 180 --fit-print --strict --classify jenks --classes 5 --out maps/series

RUN raster --raster input/demo_1.tif --zones input/zones.gpkg --id id --name label --excel input/districts.xlsx --table-id 区划代码 --value 数值 --legend 区域指标 --out maps/zone-overlay

RUN --zones input/zones.gpkg --id id --name label --excel input/districts.xlsx --value 数值 --out maps/area

RUN raster --raster landclass.tif --excel lookup.xlsx --join pixels --table-id 分类码 --value 系数 --out maps/lookup
RUN raster --raster DEM.tif --terrain hillshade --target-crs EPSG:32650 --resolution 30 --resampling bilinear --clip boundary.shp --out maps/shade
RUN raster --raster satellite.img --rgb 3,2,1 --out maps/rgb
RUN raster --raster temperature.nc --variable t2m --slice 0 --source-crs EPSG:4326 --out maps/temp
```

示例 CRS 只适用于对应输入。用已配置参考源作分区时，将 raster 替换为 hk、local 或目录键，再按[边界指南](guide.md)传参。实际海陆口径应与栅格一致。

## Excel、CSV 与点位

- Excel 接受 xlsx、xls、xlsm，CSV 须 UTF-8。--sheet 精确指定工作表名称，--header 从 1 开始。读取保存的值，不计算公式。无缓存结果时需先在表格软件中重算并保存。行政代码请用文本保存，避免数字格式的前导零丢失。
- --join auto 优先按经纬度或 X/Y 判断点位。--x 经度 --y 纬度 --point-label 站名 --value 降水量 --point-crs EPSG:4326 可明确指定。带明确经纬度表头而缺少基准时按 WGS84 暂绘并标注复核；普通 X/Y 必须指定。禁止将 GCJ-02 或 BD-09 冒充 WGS84。--legend 指表格指标，--raster-legend 指栅格值和单位。
- 点位取落入像元的值，不做空间插值。越界默认阻止出图，明确允许部分越界时用 --allow-outside。任一期无有效匹配都停止。NoData、掩膜外和越界点保留在统计表并作标记，地图只画有效点。points.gpkg 保留全部点。为避免拥挤，密集点图可能省略名称，完整数据见表。多期模式会把同一份点表用于每期，不能把它解释为各期实测值。
- --join zones 把主键列与界线代码逐一匹配。--zones 文件可选 --layer，--id、--name 为矢量字段，--table-id、--value 为表格字段。未给 --id 时仅尝试识别唯一的常用编码列。代码非空、唯一且集合一致。分区独立计算，重叠时不要把各区计数直接相加。叠加栅格时显示区域指标标注，超过 30 个区域请读 statistics.xlsx。只需面设色时省略 --raster。
- --join pixels 将整数编码栅格按对照表映射成新数值，要求每景裁剪后编码和表格代码完全匹配，仅最近邻重采样。切勿用连续影像灰度代替行政区划编码。

## 栅格处理原则

- 支持 GeoTIFF、HFA IMG、AAIGrid ASC，以及带世界文件的 PNG/JPEG。单波段自动读，多波段选 --band 1 或 --rgb 3,2,1（从 1 开始），原生 RGB 自动识别，展示采用跨期 2%–98% 拉伸。分析按原始通道的数值及比例/偏移，不把 RGB 色值解释成单一物理量。
- 普通图片无配准时，用 --gcps 文件.csv 和 --source-crs 指明坐标。列为 col,row,x,y，前两列从零起算，像元中心，左上角为原点，行向下。至少四个分散、非共线的已知控制点。仿射最小二乘，最大残差默认 1 像元（--gcp-tolerance）；必须另用独立点检查，不能凭图片猜界线。已有 CRS 不可改标签。
- NetCDF 仅支持最后两维是规则 Y、X 坐标的一维轴网格。用 --variable 指定变量，--slice 0,2 指定时间、层等前置维度的零基索引。没有 CRS 参数时先核实基准。不支持曲线网格、跨日期变更线或直接使用 0–360 经度。
- 默认在首景原始北向格网分析。用 --target-crs 进行重投影，--resolution 为目标单位，--resampling 可选 nearest、bilinear、cubic 或 average。分类用 nearest，连续量根据口径选插值。多期间强制对齐首景，后续超出范围的部分不进入结果。--nodata 追加无效原始值。--clip 文件仅作掩膜，可给 --clip-layer；--zones 兼顾拓扑检查、裁剪和统计。以像元中心判定归属，不做面积权重。记录的是处理后格网的统计值。来源之外的面积无法靠裁剪补足。
- --terrain slope、aspect 或 hillshade 仅用于以米为水平单位的单波段投影 DEM。--z-factor 是高程转米系数。坡度单位为度，坡向从北顺时针，平地坡向无定义；阴影光源方位 315°、高度 45°。不要把坡向的算术均值当成平均方向。地形计算使用相邻格网差分，掩膜边缘可能有缺值。
- --classify continuous、equal、quantile、jenks；--classes 2 至 12。Jenks 超过 6000 个数值时用等分位样本近似。自定义 --breaks 0,5,15,30,60 要包含最小、最大范围。统一跨期色带。--palette 可选 lagoon、terrain、viridis、magma、gray、RdYlGn、twilight。--dpi 可选 150、300、600。PDF 中栅格底图保留像素属性，文字和叠加线条使用矢量绘制。
- 每组最多 12 景，默认读取上限 3000 万个通道像元（--max-cells），使用内存数组。超大影像应先在本地按研究区裁切，避免盲目扩大上限。

## 结果判读

检查 report.md、report.json、preview.png、statistics.xlsx，核对原始文件哈希、分辨率、波段、有效像元数、工作表、点位匹配、分区覆盖和复核提示。统计表含格网统计、按需输出的点位取值和分区统计、处理说明。processed*.tif 为保留 NoData 的浮点结果，输出后逐块回读。恰好两幅单波段图且非坡向、存在共同有效像元时 difference.tif 是第二期减第一期，仅保留两期均有效的像元。

在安装有 ArcGIS Pro 的 Windows 上可附加 --engine arcpy 和 --template，使用[双引擎配置](engines.md)。Python 负责版式一致的 map.pdf 与 map.png；ArcPy 另建 pro/map.aprx 和分期布局 PDF。每幅地图保留显示用 RGB 和默认隐藏的数值栅格，可用后者重新设色。原生工程标注和颜色可能与 Python 版不同，以数值 GeoTIFF 和统计工作簿为分析依据。不可单独移动 APRX。未在 Windows 实机验收前不要声称工程已验证。
