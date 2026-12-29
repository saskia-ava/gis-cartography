"""Build a map only after code-wise comparison of the persisted geometry."""
from pathlib import Path
import sys, argparse, math, json
import geopandas as gpd
import pandas as pd
import numpy as np
from engines import render
from sources import reference,read,copy_vector,sha,stamp,write
from audit import normalize,compare,metric,transform,check

def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--engine',choices=['auto','python','arcpy'],default='auto')
    p.add_argument('--template',type=Path,help='ArcGIS Pro 的 .aprx 或 .aptx，指定后必须生成 APRX')
    p.add_argument('source',nargs='?',default='raster',help='hk | nuts1/2/3 | us48 | us-counties | local | catalog key')
    for k in ('title','catalog','country','state','reference','layer','issuer','version','id','name','sha256',
              'candidate','candidate-id','candidate-name','candidate-layer','mask','mask-layer','csv','value','legend'):
        p.add_argument('--'+k)
    p.add_argument('--table-id','--csv-id',dest='csv_id')
    p.add_argument('--folder',help='含单个栅格和至多一张数据表的目录')
    p.add_argument('--excel',help='Excel 工作簿或 CSV 文件')
    p.add_argument('--header',type=int,default=1)
    p.add_argument('--raster',nargs='+',help='单景或同一指标的多个本地栅格')
    for key in ('sheet','x','y','point-crs','point-label','source-crs','target-crs','gcps','clip',
                'clip-layer','variable','slice','raster-legend','breaks','periods','zones'):
        p.add_argument('--'+key)
    bands=p.add_mutually_exclusive_group()
    bands.add_argument('--band',type=int)
    bands.add_argument('--rgb')
    p.add_argument('--dpi',type=int,choices=[150,300,600],default=300)
    p.add_argument('--join',choices=['auto','points','zones','pixels'],default='auto')
    p.add_argument('--resampling',choices=['nearest','bilinear','cubic','average'],default='nearest')
    p.add_argument('--classify',choices=['continuous','equal','quantile','jenks','custom'],default='continuous')
    p.add_argument('--classes',type=int,default=5)
    p.add_argument('--palette',choices=['lagoon','terrain','viridis','magma','gray','RdYlGn','twilight'])
    p.add_argument('--terrain',choices=['slope','aspect','hillshade'])
    p.add_argument('--resolution',type=float)
    p.add_argument('--z-factor',type=float,default=1)
    p.add_argument('--gcp-tolerance',type=float,default=1)
    p.add_argument('--max-cells',type=int,default=30000000)
    p.add_argument('--nodata',type=float)
    for key in ('raster-issuer','raster-version','point-zone','year','year-column','raster-unit','checkpoints'):
        p.add_argument('--'+key)
    p.add_argument('--expect-rows',type=int)
    p.add_argument('--max-check-px',type=float)
    p.add_argument('--print-width-mm',type=float)
    p.add_argument('--fit-print',action='store_true',help='按指定印刷宽度提高字号下限，重新检查冲突')
    p.add_argument('--strict',action='store_true')
    p.add_argument('--allow-outside',action='store_true')
    p.add_argument('--max-m2',type=float,default=0)
    p.add_argument('--max-m',type=float,default=0)
    p.add_argument('--out',required=True,type=Path)
    return p

def build(a,report):
    if a.folder:
        from inspect_inputs import discover
        discover(a)
    if (a.year or a.year_column or a.expect_rows is not None or a.point_zone) and not (a.excel or a.csv):
        raise ValueError('表格核验参数需要 Excel 或 CSV')
    if a.print_width_mm is not None and not 0<a.print_width_mm<=2000: raise ValueError('请核实印刷宽度，单位毫米')
    if a.fit_print:
        if not a.print_width_mm: raise ValueError('--fit-print 需要 --print-width-mm')
        report['font_floor_pt']=round(6.2*13*25.4/a.print_width_mm,3)
    if a.checkpoints or a.max_check_px is not None:
        if not a.checkpoints or len(a.raster or [])!=1 or a.max_check_px is None or not 0<=a.max_check_px<float('inf'):
            raise ValueError('独立检查需单景栅格、--checkpoints 和有依据的 --max-check-px')
    if not a.raster and (a.point_zone or a.raster_unit): raise ValueError('请提供栅格')
    if a.csv and a.excel: raise ValueError('请只选一个表格')
    if a.raster:
        report.update(raster_issuer=a.raster_issuer or (a.issuer if a.source=='raster' and not a.zones else None),
                      raster_version=a.raster_version or (a.version if a.source=='raster' and not a.zones else None))
        if not (report['raster_issuer'] or '').strip() or not (report['raster_version'] or '').strip():
            report['review'].append('栅格来源或版次未注明，请核对 --raster-issuer 和 --raster-version')
    if a.zones:
        if a.source!='raster' or a.reference: raise ValueError('--zones 与现有参考冲突')
        a.source='local'
        a.id=a.id or '__auto_zone_key__'
        a.reference=a.zones
        if not a.issuer or not a.version:
            report['review'].append('用户分区文件无完整来源或版次，须复核')
        a.issuer=a.issuer or '本地分区数据'
        a.version=a.version or '版次未注明'
    if a.raster:
        from raster_job import run
        return run(a,report)
    if a.source=='raster': raise ValueError('请提供 --raster，或指定矢量来源')
    if a.join not in ('auto','zones') or a.clip or a.terrain or a.target_crs or a.gcps:
        raise ValueError('相关参数需要 --raster')
    if a.classify!='continuous' or a.breaks or a.palette: raise ValueError('自定义栅格分级和色带需要 --raster')
    return vector(a,report)

def vector(a,report,prepare=False):
    out=a.out
    if not all(math.isfinite(x) and x>=0 for x in (a.max_m2,a.max_m)):
        raise ValueError('误差阈值必须为有限非负数')
    raw,cfg,info=reference(a,out)
    report.update(selection=dict(source=a.source,country=a.country,state=a.state),source=cfg,snapshot=info,reference_crs=str(raw.crs),limit_m2=a.max_m2,limit_m=a.max_m)
    if cfg['id']=='__auto_zone_key__':
        from sheets import field
        cfg['id']=field(raw,'key')
        if not cfg['id']: raise ValueError(f'分区代码不明确，用 --id 选择 {list(raw.columns)}')
        if not cfg.get('name'): cfg['name']=field(raw,'label')
    ref=normalize(raw,cfg['id'],cfg.get('name'))
    report['reference_count']=len(ref)
    if a.source=='hk': report['review'].append('香港区划下载快照日期不能证明边界生效日期，请核对适用版次')
    crs=metric(ref)
    report['metric_crs']=crs.to_wkt()
    ref_m=transform(ref,crs)
    test=ref
    names=True
    if a.candidate:
        path,data=copy_vector(a.candidate,out/'candidate')
        report['candidate']=data
        name=a.candidate_name or cfg.get('name')
        test=normalize(read(path,a.candidate_layer),a.candidate_id or cfg['id'],name)
        names=bool(cfg.get('name') and name)
        same=info['files']==data['files'] or a.candidate==cfg['path']
        prior=Path(a.candidate).with_name('report.json')
        if Path(a.candidate).name=='checked.gpkg' and prior.is_file() and prior.stat().st_size<2_000_000:
            try:
                old=json.loads(prior.read_text(encoding='utf-8'))
                if (old['output_sha256']==data['files']['raw.gpkg']
                    and old['snapshot']['files']==info['files']
                    and old['mode'] in ('export-integrity','same-input')):
                    same=True
                    report['linked_report_sha256']=sha(prior)
            except (KeyError,ValueError,TypeError):
                report['review'].append('无法解析待检文件的历史报告，需人工确认数据来源')
        report['mode']='same-input' if same else 'candidate-vs-reference'
        if same: report['review'].append('两份数据同源，无法独立复核')
    else:
        report['mode']='export-integrity'
    if not cfg.get('name'): report['review'].append('未提供名称列，只核对代码和几何')
    mask=None
    if a.mask:
        path,data=copy_vector(a.mask,out/'mask')
        report['mask']=data
        z=read(path,a.mask_layer)
        check(z)
        mask=transform(z,crs).geometry.union_all()
    test=test.copy()
    if a.value and not (a.csv or a.excel): raise ValueError('--value 需搭配 --csv 或 --excel')
    if a.candidate and not names and cfg.get('name'): report['review'].append('缺少对照名称列')
    if a.csv or a.excel:
        from sheets import join,table
        test['value']=join(a,table(a,report),test.index,report).reindex(test.index)
    # Read the actual GeoPackage back. Keep the source CRS in the deliverable.
    file=out/'checked.gpkg'
    test.reset_index().to_file(file,layer='districts',driver='GPKG',index=False)
    saved=read(file,'districts')
    final=normalize(saved,'code','label')
    if a.csv or a.excel: final['value']=saved.set_index('code')['value']
    report.update(output_crs=str(final.crs),output_count=len(final),output_sha256=sha(file))
    if not (final.crs.equals(test.crs) and final.index.equals(test.index) and final.label.equals(test.label)
            and final.geometry.geom_equals(test.geometry,align=False).all()):
        raise ValueError('写入后几何或区划代码变化，禁止出图')
    if (a.csv or a.excel) and not np.array_equal(final['value'].to_numpy(),test['value'].to_numpy()):
        raise ValueError('写入后专题值变化，禁止出图')
    projected=transform(final,crs)
    ok=compare(ref_m,projected,out,a.max_m2,a.max_m,names,report,mask)
    report['within_limits']=bool(ok)
    if not ok:
        report['status']='FAIL'
        return 2
    if prepare: return 0
    mode='输入与参考对比' if report['mode']=='candidate-vs-reference' else '同源导出核对'
    render(a,projected,report,a.title or cfg['title'],cfg['issuer'],cfg['version'],
         (a.legend or a.value) if (a.csv or a.excel) else None,mode)
    report['status']='REVIEW' if report['review'] else 'MATCH'
    return 0

def main():
    a=parser().parse_args()
    try:
        a.out.mkdir(parents=True,exist_ok=False)
    except FileExistsError:
        sys.exit('输出目录已存在，请换新目录以保留旧结果')
    r=dict(skill_version='3.1',dpi=a.dpi,start_utc=stamp(),status='ERROR',review=[],
           scope='相对于所选参考的几何一致性；未验证绝对定位精度、参考时效、权属、审图合规或发布资格。')
    try:
        import warnings
        with warnings.catch_warnings(record=True) as logs:
            warnings.filterwarnings('once',message='Glyph .*missing.*')
            rc=build(a,r)
        if rc==0:
            missing={str(w.message) for w in logs if 'Glyph ' in str(w.message) and 'missing' in str(w.message)}
            if missing:
                r['missing_glyphs']=sorted(missing)[:30]
                r['review'].append('字体缺字，请检查 GIS_FONT')
            from standards import proof,seal
            proof(a,r)
            r['status']='REVIEW' if r['review'] else 'MATCH'
            if r['review'] and a.strict:
                rc=3
                r['review'].append('严格模式未通过，保留工作稿及诊断，禁止作为定稿交付')
    except Exception as e:
        r['status']='ERROR'
        r['error']=f'{type(e).__name__}: {e}'
        rc=1
    r['end_utc']=stamp()
    write(a.out/'report.json',r)
    lines=['# GIS 制图核验  /  '+r['status'],r['scope']]
    if 'grids' in r:
        for grid in r['grids']:
            lines.append(f"{grid['file']}  ·  {grid['width']} × {grid['height']}  ·  {grid['crs']}  ·  输入有效像元 {grid['valid']:,}")
        if 'grid' in r:
            t=r['grid']
            lines.append(f"分析格网  {t['width']} × {t['height']}  ·  {t['crs']}  ·  {t['resampling']}")
        for record in r.get('outputs',[]):
            lines.append(f"{record['period']}  ·  有效像元 {record['valid']:,}  ·  无效或掩膜 {record['masked']:,}  ·  {record['file']}  ·  逐块回读一致")
    if 'difference' in r:
        diff=r['difference']
        lines.append(f"差值栅格  {diff['description']}  ·  共同有效像元 {diff['valid']:,}  ·  平均差值 {diff['mean']:+.6g}")
    if 'table' in r:
        t=r['table']
        lines.append(f"数据表  {t['file']}  ·  {t.get('sheet') or 'CSV'}  ·  {t['rows']} 行  ·  {t.get('join','zones')}")
    if 'points' in r:
        for rec in r['points']:
            lines.append(f"{rec['period']}  ·  匹配点位 {rec['ok']}  ·  越界 {rec['outside']}  ·  无有效像元 {rec['nodata']}")
    if r.get('breaks'): lines.append("分级界点  "+', '.join(f'{v:.6g}' for v in r['breaks']))
    if 'engine' in r:
        e=r['engine']
        lines.append(f"制图引擎  {e['requested']} → {e.get('selected') or '不可用'}")
        if e.get('reason'): lines.append(e['reason'])
        if e.get('aprx'): lines.append(f"ArcGIS Pro {e['version']}  ·  {e['aprx']}  ·  已重新打开并核对 {e['features']} 个要素")
    if 'source' in r:
        cfg=r['source']
        lines.extend([f"数据来源  {cfg['issuer']} · {cfg['version']}",cfg.get('usage','')])
    if 'within_limits' in r:
        t=r['output_topology']
        lines.extend([f"核对模式  {r['mode']}  ·  参考 {r['reference_count']} 个，输出 {r['output_count']} 个",
             f"单区最大对称差 {r['max_district_delta_m2']:.6g} m²，最大离散 Hausdorff 距离 {r['max_discrete_hausdorff_m']:.6g} m",
             f"范围缺口 {r['gap_m2']:.6g} m²，多出 {r['excess_m2']:.6g} m²，覆盖基准 {r['coverage_basis']}",
             f"投影后有 {t['overlap_pairs']} 对重叠，共 {t['pair_overlap_m2']:.6g} m²，内环 {t['interior_voids']} 个，共 {t['void_m2']:.6g} m²。",
             '异常代码  '+(', '.join(r['code_failures']) or '无')])
    if 'grids' in r:
        lines.append(f"栅格来源  {r.get('raster_issuer') or '未注明'}  ·  {r.get('raster_version') or '版次未注明'}  ·  原始单位 {r.get('input_unit') or '未注明或不适用'}")
    if 'year' in r.get('table',{}):
        lines.append(f"筛选年份  {r['table']['year']}  ·  原有 {r['table']['input_rows']} 行，选中 {r['table']['rows']} 行")
    if 'membership' in r:
        m=r['membership']
        lines.append(f"矢量分区外 {m['outside']} 个点  ·  多重归属 {m['multiple']}  ·  申报区划不符 {m.get('mismatches','未提供对照列')}")
    if 'checkpoints' in r:
        c=r['checkpoints']
        lines.append(f"检查点 {c['count']}  ·  RMSE {c['rmse_px']:.6g} px  ·  最大偏差 {c['max_px']:.6g} px  ·  阈值 {c['limit_px']} px")
    if 'scale' in r:
        sc=r['scale']
        lines.append(f"图心比例尺  {sc['ticks']} {sc['unit']}  ·  椭球复算全长 {sc['measured_m']:.6g} m  ·  {sc['label']}")
    if 'layout' in r:
        layout=r['layout']
        lines.append(f"检查文字 {layout['text_count']} 项  ·  疑似重叠 {len(layout['overlaps'])} 对  ·  越页 {len(layout['outside'])} 处")
    if 'class_counts' in r:
        lines.append(f"分级核对  {r['classification']}  ·  {len(r['breaks'])-1} 级  ·  逐期像元数及色值见统计表"+('  ·  自然断点按 6000 个分位样本计算' if 'jenks_quantile_sample' in r else ''))
    if 'print_proof' in r:
        p=r['print_proof']
        lines.append(f"印刷宽度 {p['print_width_mm']:.2f} mm  ·  最小字号 {p['smallest_pt']} pt  ·  有效分辨率 {p['effective_dpi']:.1f} DPI")
        lines.append('校样提示  '+('、'.join(p['risks']+p['unchecked']) or '未触发色差和字号提示')+'。请人工核对 proof 目录中的灰度和色觉模拟。')
    lines.extend(r['review'])
    if 'error' in r: lines.append(r['error'])
    msg='\n\n'.join(s for s in lines if s)
    (a.out/'report.md').write_text(msg+'\n',encoding='utf-8')
    if rc in (0,3): seal(a.out)
    print(msg)
    return rc
if __name__=='__main__':
    sys.exit(main())
