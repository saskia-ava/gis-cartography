"""Evidence checks on the actual observations, independent of the rendered image."""
import numpy as np
import pandas as pd
from pyproj import CRS

def filter_table(a, df, meta):
    # Never infer that a column of dates, years, or IDs is a measured quantity.
    years = [k for k in df if k.casefold() in ('year','年份','年度','年','统计年份')]
    if a.year_column:
        if a.year_column not in df: raise ValueError('找不到年份列 '+a.year_column)
        years = [a.year_column]
    if len(years)>1: raise ValueError('多个年份列，请用 --year-column 指定')
    if a.year is not None and not years: raise ValueError('按年筛选需要 --year-column 或明确的年份列')
    if years:
        col = years[0]
        values = df[col]
        if a.year is None and (values.eq('').any() or values.nunique()!=1):
            raise ValueError('表内年份缺失或有多个年份，用 --year 精确选择，禁止混算')
        year = a.year if a.year is not None else values.iloc[0]
        if not year.strip(): raise ValueError('年份不可为空')
        df = df[values==year].reset_index(drop=True)
        if df.empty: raise ValueError(f'表内没有 {year} 年数据')
        a.year_column = col
        meta.update(year_column=col, year=year, input_rows=meta['rows'], rows=len(df))
    if a.expect_rows is not None and len(df)!=a.expect_rows:
        raise ValueError(f'表格有效行数 {len(df)} 与预期 {a.expect_rows} 不符')
    return df

def point_membership(pts, df, zones, overlay, a, r):
    """Point-in-polygon is distinct from pixel-centre rasterization, especially at edges."""
    import shapely
    permitted = np.ones(len(pts),dtype=bool)
    if zones is not None:
        ids=[[] for _ in range(len(pts))]
        left,right=zones.sindex.query(pts.geometry,predicate='intersects')
        for i,j in zip(left,right): ids[i].append(str(zones.index[j]))
        pts['zone_codes']=[' | '.join(sorted(keys)) for keys in ids]
        multiple=sum(len(keys)>1 for keys in ids)
        permitted &= np.array([bool(keys) for keys in ids])
        r['membership']=dict(outside=int((~permitted).sum()),multiple=multiple)
        if multiple: r['review'].append(f'{multiple} 个点落在公共边界或重叠区，保留所有候选分区')
        if a.point_zone:
            if a.point_zone not in df: raise ValueError('找不到点位所属区划列 '+a.point_zone)
            bad=[i+1 for i,(code,keys) in enumerate(zip(df[a.point_zone],ids)) if code not in keys]
            r['membership'].update(field=a.point_zone,mismatches=len(bad),failed_rows=bad[:50])
            if bad: raise ValueError(f'点位实际位置与申报分区不符，筛选后数据行 {bad[:20]}')
            pts['declared_zone']=df[a.point_zone]
    if overlay is not None:
        permitted &= shapely.covers(overlay.geometry.union_all(),pts.geometry.array)
    pts['in_area']=permitted
    if not permitted.all() and not a.allow_outside:
        raise ValueError(f'{int((~permitted).sum())} 个点在矢量区域外，请核对边界或基准，部分越界需明确 --allow-outside')

def checkpoints(a,r):
    """Compare independent pixel-centre check points against the original affine."""
    from sources import sha
    from affine import Affine
    from pathlib import Path
    f=Path(a.checkpoints)
    cols=['col','row','x','y']
    v=pd.read_csv(f)[cols].to_numpy(dtype=float)
    g=r['grids'][0]
    if (not len(v) or not np.isfinite(v).all() or len(np.unique(v[:,:2],axis=0))!=len(v)
            or len(np.unique(v[:,2:],axis=0))!=len(v)):
        raise ValueError('检查点为空、重复或非有限数值')
    if ((v[:,:2]<0).any() or (v[:,0]>=g['width']).any() or (v[:,1]>=g['height']).any()):
        raise ValueError('检查点超出原图范围')
    if a.gcps:
        fit=pd.read_csv(a.gcps)[cols].to_numpy(dtype=float)
        if any(set(map(tuple,v[:,s])) & set(map(tuple,fit[:,s])) for s in (slice(0,2),slice(2,4))):
            raise ValueError('检查点与拟合控制点重复，无法独立核验')
    t=Affine(*g['affine'])
    x,y=t*(v[:,0]+.5,v[:,1]+.5)
    u,w=(~t)*(v[:,2],v[:,3])
    err=np.hypot(u-.5-v[:,0],w-.5-v[:,1])
    # Retain original CRS units, never label degrees as metres.
    unit=CRS(g['crs']).axis_info[0].unit_name
    result=pd.DataFrame(v,columns=cols)
    result['dx']=x-v[:,2]; result['dy']=y-v[:,3]; result['error_px']=err
    result.to_csv(a.out/'checkpoints.csv',index=False,encoding='utf-8-sig')
    r['checkpoints']=dict(file=f.name,sha256=sha(f),count=len(v),coordinate_unit=unit,
        rmse_px=float(np.sqrt(np.mean(err**2))),max_px=float(err.max()),limit_px=a.max_check_px)
    if err.max()>a.max_check_px+1e-9: raise ValueError('独立检查点最大偏差超过 --max-check-px，见 checkpoints.csv')
    if len(v)<3: r['review'].append('检查点不足三个，不能据此推断全图精度')

def units(a,r):
    # Preserve unit case (mW, MW). A user-supplied declaration only fills gaps.
    found={g['units'].strip() for g in r['grids'] if g['units'].strip()}
    if a.raster_unit is not None:
        if not a.raster_unit.strip(): raise ValueError('栅格单位不可为空')
        found.add(a.raster_unit.strip())
    if len(found)>1: raise ValueError(f'栅格单位冲突 {sorted(found)}，先将数值换算到同一单位')
    unit=next(iter(found),'')
    if not a.raster_unit and any(not g['units'].strip() for g in r['grids']):
        if len(r['grids'])>1 and found:
            raise ValueError('部分时期缺少单位，请逐景核实后用 --raster-unit 确认')
        r['review'].append('部分栅格缺少单位，核对后用 --raster-unit 声明原始单位')
    r['input_unit']=unit
    if a.terrain and unit:
        factor={'m':1.,'米':1.,'metre':1.,'meter':1.,'cm':.01,'mm':.001,'ft':.3048,'km':1000.}.get(unit)
        if factor is None or not np.isclose(a.z_factor,factor,rtol=1e-8,atol=0):
            raise ValueError('DEM 高程单位与 --z-factor 不一致或无法验证，请先换算为米')
    outunit={'hillshade':'','slope':'°','aspect':'°'}.get(a.terrain,unit)
    if a.join=='pixels': outunit=''
    r['output_unit']=outunit
    if outunit:
        import re
        legend=a.raster_legend or {'slope':'坡度','aspect':'坡向'}.get(a.terrain,'栅格值')
        suffix=re.search(r'[（(]([^()（）]+)[）)]$',legend)
        if suffix and suffix[1].strip()!=outunit:
            raise ValueError('图例单位与栅格单位不同，请检查数值和图例')
        if not suffix: legend+=f'（{outunit}）'
        a.raster_legend=legend
