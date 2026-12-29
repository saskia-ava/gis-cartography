# 双引擎运行指南

在 Antigravity 中调用 `/gis-cartography`。命令示例以技能文件夹为当前目录；别处执行时替换脚本路径。分发 ZIP 解压后保留顶层 gis-cartography 目录，放入项目 .agents/skills 或用户 ~/.gemini/config/skills。两处只需保留一份。

## 如何选用

| 参数 | 行为 |
|---|---|
| --engine auto（默认） | macOS 和 Linux 用开源 Python。Windows 先尝试 ArcPy，不可用或导出失败时记录原因，保留诊断并回退。 |
| --engine python | 完全跳过 ArcGIS 探测。输出 PDF、300 DPI PNG、预览、GeoPackage 和校验报告。 |
| --engine arcpy | 强制真实 ArcGIS Pro，不能生成可回读工程时返回错误。显式添加 --template 也禁止回退。 |
| --doctor | 仅检查当前引擎与环境安装标记，不取数、不生成地图。引擎探测不能替代实际渲染测试。 |

两条路径都使用隔离的 Python 3.11–3.13 环境完成取数和质量检查。第一次运行需要 curl 和 PyPI 访问权限。不要在 Pro 的默认环境安装 GeoPandas，不要把 ArcPy 通过 pip 安装到开源环境。

## Windows 上的 ArcGIS Pro

1. 使用已授权、可运行独立 ArcPy 脚本的 ArcGIS Pro 3.3 或更高版本。默认搜索注册表与常见安装路径。自定义环境可设置 ARCGIS_PRO_PYTHON 指向受信任的 Pro 环境中 python.exe 的绝对路径。
2. 工程模板按顺序查找：命令参数、GIS_PRO_TEMPLATE、GIS_SKILL_HOME 下的 blank.aprx 或 blank.aptx（默认 %USERPROFILE%\.cache\gis-cartography），最后搜索 Pro 安装资源的模板目录。安装目录未必包含可用模板。准备一个空白工程即可重复使用。不要把私有业务工程当作分发模板。
3. `--template` 提供起始工程，保留其中已有内容，另建地图与布局。不会套用已有布局、清空工程或更改原件。使用非空模板时，副本可能仍包含原图层、连接和文档路径，分享前需检查。下载的模板必须来源可信。
4. 可选的 PowerShell 示例（安装了独立 Python 3.12 时）：

```powershell
$env:GIS_PRO_TEMPLATE = "D:\GIS\blank.aprx"
py -3.12 scripts/run.py --doctor --engine arcpy
py -3.12 tests/check_pro.py --out D:\GIS\test-01
py -3.12 scripts/run.py hk --engine arcpy --out D:\GIS\hk-01
```

实机自检仅使用本地生成的模拟格网，分别验证分类图、数值专题图及栅格与点位叠加。栅格输出的工程结构见[栅格指南](raster.md)。首次安装依赖仍需联网。输出目录必须不存在。自检失败时保留错误信息，先检查授权、模板、解释器和数据源支持。没有真实 ArcGIS Pro 时不得声称已通过 Windows 实机验证。

## 输出与限制

- ArcPy 在单独进程中使用经过校验的 checked.gpkg，不重新绘制或简化源边界。源文件保留原 CRS，地图采用局部 LAEA 等积投影。分类色与开源版一致，数值专题图采用最多 5 级等距设色，开源版使用连续渐变。ArcGIS 使用原生标注、标题、图框、指北针和比例尺；大于 18 区的分类图省略长图例。导出前回读工程，核对地图框、图层路径、代码、名称、非空几何、专题值和符号类型。结果仍需目视复核文字、布局与显示比例。
- 交付完整输出目录，包括 checked.gpkg、pro/map.aprx、pro/work.gdb 和可能存在的模板资源。工程引用外部数据，单独移动 APRX 可能断链。工程中已有的其他模板资源不在自动校验范围内。pro-incomplete 为失败诊断，不能交付为成功工程。
- 自动模式因 ArcPy 失败时可输出 Python 地图。明确要求 ArcGIS 时禁止用其他格式冒充 APRX。边界校验失败或源文件哈希变化时停止，不能换引擎绕过。
- 原生接口依据 [ArcGISProject](https://pro.arcgis.com/en/pro-app/latest/arcpy/mapping/arcgisproject.htm)、[工程对象](https://pro.arcgis.com/en/pro-app/latest/arcpy/mapping/arcgisproject-class.htm)、[Layout](https://pro.arcgis.com/en/pro-app/latest/arcpy/mapping/layout-class.htm) 和 [Extract Package](https://pro.arcgis.com/en/pro-app/latest/tool-reference/data-management/extract-package.htm)。
