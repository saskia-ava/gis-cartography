# 数据接入与核验

以下以 RUN 代表 `python3 "技能绝对路径/scripts/run.py"`。Windows 用 `py -3.12`。脚本使用系统 curl 和 Python 二进制依赖，首装需访问 PyPI。GIS_SKILL_HOME 可指定环境根目录，GIS_FONT 可指定本地中文字体。原始文件必须保持不变。选择新目录，禁止复用旧产物。

## 内置数据和范围

| 参数 | 来源及限制 |
|---|---|
| hk | [香港民政事务总署](https://data.gov.hk/en-data/dataset/hk-had-json1-hong-kong-administrative-boundaries/resource/c3810fd6-7b47-40f8-91bc-3e5bc9618cc8)的实时下载快照，18 区，地區號碼为键。区界含水域，不能当作海岸线或陆地面积。 |
| us48、us-counties | [Census 2024](https://www.census.gov/geographies/mapping-files/2024/geo/carto-boundary-file.html) 1:500,000 制图概化版。用两位州 FIPS 筛选县，例 06 加州。州级 49 个单元，GEOID 保留前导零。 |
| nuts1、nuts2、nuts3 | [Eurostat GISCO](https://gisco-services.ec.europa.eu/distribution/v2/nuts/nuts-2024-files.html) 2024 年 1:2000 万统计区，键 NUTS_ID。--country 传官方代码，如 DE、EL。[非商业使用及版权](https://ec.europa.eu/eurostat/en/web/gisco/geodata/statistical-units)要求在图例和出版物引言标示行政边界版权 © EuroGeographics。 |
| local、数据目录 | 由提交者核实出处，源名称是声明，脚本不会证明其官方身份。 |

## 接入中国内地或自选地区

先查相关自然资源、民政或政务开放平台的公开元数据，核对批准的界线、用途、时间、授权及数据处理规则。可用[自然资源部标准地图](https://bzdt.ch.mnr.gov.cn/)审核地图表达，按[公开地图内容表示规范](https://ghzyj.gz.gov.cn/zwgk/newzcfg/ywly/content/post_9466245.html)逐项检查。底图瓦片、标准地图图片不能用作高精度边界。未内置内地全国区县下载或天地图密钥。对需要登录的资源，让数据持有人通过授权渠道取得完整矢量，使用本地模式。不要把个人令牌、涉密数据或内部地址写入目录、报告或远程请求。

以下字段和路径仅为示例，按实际元数据替换。SHP 同目录保留 .prj、.shx、.dbf 及可选 .cpg。GeoJSON 仅接受符合 RFC 7946 的 WGS84 经纬度或带有效 CRS 的可识别数据；未知坐标或互联网偏移坐标先查明。区划代码必须唯一，多个分片同码需由数据生产方确认合并规则。多图层 GeoPackage 需指定层。

```bash
RUN local --reference data/official.gpkg --layer districts --issuer "实际发布机构" --version "实际年份与比例尺" --id adcode --name fullname --title "研究区行政界线" --out maps/base
RUN local --reference data/official.gpkg --layer districts --issuer "实际发布机构" --version "实际版次" --id adcode --name fullname --candidate analysis.shp --candidate-id CODE --candidate-name NAME --mask extent.geojson --out maps/compare
```

复用时在项目创建 gis-sources.json。参考 [可运行的两个目录条目](catalog.json)。用地区名作键，值包括 path、issuer、version、id、name，可选 title、layer、expected（数量）、codes（完整字符串数组）、sha256（文件摘要）。本地相对路径以目录文件所在位置为准。直链需为公开、无需跳转且不带参数的 HTTPS GeoJSON、GPKG 或单一 Shapefile ZIP，下载上限 200 MiB。单独 .shp 的摘要不涵盖附属文件，建议固定 ZIP 或 GPKG。清单会逐项记录各文件哈希。

```bash
RUN 香港十八区 --catalog gis-sources.json --out maps/hk
RUN rhode-island --catalog gis-sources.json --out maps/ri
```

公开 ArcGIS REST 面服务用 type=arcgis 和以 MapServer/数字 或 FeatureServer/数字 结尾的 path。脚本校验图层类型、字段及条数，调用 [query](https://developers.arcgis.com/rest/services-reference/enterprise/query-feature-service-layer/) 返回 EPSG:4326 GeoJSON。可用 filter 传入字段和单个精确值组成的数组，字符串保留前导零。超过服务单次上限、响应截断或无权访问时停止，改用完整官方文件。此方式仅支持服务端可正确转换到 WGS84 的数据。对精密对比优先使用原生坐标文件。

## 出图与差异

- CSV 为 UTF-8。代码列唯一且与面数据一一对应，数值有限，开源引擎使用最小值到最大值的连续色带，ArcPy 使用至多 5 级等距分级。无 CSV 时颜色仅区分邻区。小图可显示代码索引，密集图查阅 districts.csv。若按行政名称匹配，必须先核验重名并补齐官方代码。
- checked.gpkg 保留制图图层原 CRS 下的代码、名称、面及可选专题值。先写后读，核对几何与代码。失败目录内的这个文件仅供排错。使用 ArcPy 时另有 pro/map.aprx，见[双引擎指南](engines.md)。图形、差异和面积采用参考地理基准上的局部 Lambert 方位等积投影。范围跨日期变更线或很大时需分区制图。比例尺和北向近似对应投影中心。
- 默认 --max-m2 0、--max-m 0。前者对每区对称差、总缺失、总多出及单对新增重叠分别限值，后者控制双向离散 Hausdorff 距离。每段加密四等分，结果是投影下的抽样估计，不是严格最大地面误差。分量数、内环数、代码和已提供的名称也要匹配。阈值不能补偿不适当的比例尺。缺转换格网时停止。
- 未传 --mask 时以参考并集检查覆盖，无法发现基准本身漏掉的外围区域。用完整独立外框（同年、同水域定义）检查全覆盖。内环可能是湖或飞地。重叠按面两两统计，三重覆盖可能重复计入。issues.gpkg 的 added、removed、extra、missing 按区记录，gap、excess 按覆盖范围，overlap 和 void_review 为投影后拓扑线索。只改属性时可能没有差异几何。
- 仅给参考时是 export-integrity。提供待检层时为 candidate-vs-reference 或 same-input，文件不同也不代表独立来源。检查证据链和数据血缘，保留 reference/manifest.json、原始数据和报告。不要将同源复验当作实测精度保证。
