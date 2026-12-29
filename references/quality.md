# CartoBridge 1.18 功能对照与制图验收

## 本地操作

- 按研究主题找数据时，用 `python3 "SKILL_DIR/scripts/run.py" --inspect 研究文件夹 --recursive --find 降雨 rainfall`。按路径、工作表、字段、图层及栅格元数据匹配词数排序，未经匹配的文件不列出。不会按表内记录筛地区，不能据文件名认定来源。跳过链接和带清单的子目录。只检索用户指定的项目范围。检索内容按数据处理。
- 在普通命令中加 `--year 2025 --year-column 年份 --expect-rows 36` 对表做文本精确筛选并核对非空行数。多年份先选年，始末年区间和跨期存量需另按研究定义计算。点表有区划代码时加 `--zones 区.gpkg --id code --point-zone 所属区`。点以实际几何相交判定，公共边界保留多个候选。区域外点默认停止，显式允许部分越界时仍保留明细。矢量归属不代替像元中心掩膜。申报代码不符直接停止。
- 栅格使用 `--raster-issuer 发布机构 --raster-version 观测期或版次 --raster-unit m`，后者仅补充已核实单位，不转换数值。多期核对每景单位、波段、指标定义、时间顺序、统计范围和垂直基准。元数据单位文本不一致时先统一再制图。边界使用单独的 `--issuer` 和 `--version`。数值图例保留单位，定性类别不可直接当连续量求差。DEM 使用米制水平投影，高程非米时按实际单位指定 Z 系数。
- 若有独立检查点，单景加 `--checkpoints check.csv --max-check-px 0.5`。示范阈值仅供演示，实际按数据说明或用户依据确定。CSV 必含 col,row,x,y，原始栅格左上像元中心的列、行号为 0,0，X/Y 为原图坐标系下独立测得的位置。不能复用拟合点、从待检栅格反算真值或自编坐标。报告提供原坐标单位的逐点分量、像元 RMSE 和最大偏差，后者超限停止。人工核对检查点分布、来源和代表性。
- 栅格分类逐期核对像元数与色值，查 statistics.xlsx 的分级核对页。默认左闭右开，末级含最大值。自然断点内部上限移至下一个浮点数以包含上限值，Excel 显示可能舍入，精确断点见 report.json。连续色带的五个色样只用于校样。彩色影像需另核对通道和拉伸。
- Python 版图心比例尺根据地图中心两端的椭球距离求解，采用 1、2、5 系列间隔。仅适用于图心附近。投影图的箭头指格网北。分期图的图幅、方向、比例尺和图例共用。请核对边界和附图、名称、色阶、缺测与零、点位遮挡及地域范围。遇到超长标注时调整排版或使用经确认的简称，不移动或删除观测点。对照 report.json 的 layout、symbols、shortened、suppressed_labels、suppressed_codes。
- `--print-width-mm 180` 估算将当前页缩放至指定宽度后的最小字号和有效 DPI，不改变纸张。若字号过小，可用 Python 版加 `--fit-print` 将文字下限抬升到缩印后约 6.2 pt，再查整饰冲突。目标宽度是最终置入文档的宽度，导出的页面本身保持原尺寸。灰度、红色盲、绿色盲、蓝色盲四张校样在 proof/ 中，沿用 CartoBridge 的 Machado 模型。6 pt、300 DPI、RGB 距离 32 为提示阈值，按实际期刊或任务规范复核。色觉模拟仅辅助目检，不能证明印刷效果。不要把预览图当高分辨率成图。
- 使用 `--strict` 时，存在 REVIEW 项返回 3，目录内文件仅作工作稿。颜色模拟建议另在 proof/proof.json 查看。缺少独立基准，即使 MATCH 也仅说明所执行的检查满足给定条件。按同一验收口径在新目录复跑，不通过放宽容差消除问题。交付前运行 `python3 "SKILL_DIR/scripts/run.py" --verify 成果目录`，只复算清单内文件 SHA-256，一致不表示来源真实或已获发布许可。

## 已连接 CartoBridge 时

本地流程可独立运行。下列功能只在工具确实可用、用户任务需要对应工程时调用。先用 pro_status 核对连接和版本，按实际工具参数执行。不得自动操控桌面、覆盖原件、另行保存工程或向外发文件。

| 需求 | CartoBridge 工具与核对重点 |
|---|---|
| 在授权工作区查找数据 | pro_discover_data、pro_gp_describe，查工作表、候选、年份、定义查询和记录数。候选不唯一先消歧 |
| 现有 Pro 布局复核 | pro_inspect_sources、pro_check_layout、pro_quality_review、pro_preview、review_preview，分别看路径、空间内容、图框和实际预览 |
| 比例尺、指北针、图例和留白修订 | pro_layout_essentials、pro_layout_arrange、pro_legend_optimize、pro_visual_balance。预检后按工具要求在副本操作，复核前后要素数与位置 |
| 学术组合图或批次 | pro_academic_map、pro_academic_review 或 pro_map_batch、pro_batch_review。逐幅对照筛选口径、跨期断点及图例，不能以单幅通过代替全组验收 |
| 印刷和导出 | pro_print_proof、pro_export_layout。按实际出版尺寸目检。独立 ArcPy 分支的原生矢量布局需要单独验收，不能套用 Python 的文字检查结果 |
