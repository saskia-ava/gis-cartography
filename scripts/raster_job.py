"""Run one or more raster periods through the same QA, overlay and rendering pipeline."""
from copy import copy
from pathlib import Path
import numpy as np
import pandas as pd
import geopandas as gpd
from pyproj import CRS, Transformer
from rasterio.features import geometry_mask
from rasterio.transform import rowcol
from affine import Affine
from grid import read_grid,align,save_grid,terrain
from audit import transform,check
from sources import copy_vector,read,sha
from sheets import field,table,join,choose_value,numeric,workbook

def args_ok(a,r):
    if any(not np.isfinite(x) or x<=0 for x in (a.gcp_tolerance,a.z_factor,a.max_cells)):
        raise ValueError('控制点容差、Z 系数和网格上限必须为正数')
    if a.nodata is not None and not np.isfinite(a.nodata): raise ValueError('NoData 参数须为有限数值')
    if a.join=='points' and a.csv_id: raise ValueError('点位模式无需表格关联代码，请用 --point-label 指定名称')
    if a.resolution is not None and not 0<a.resolution<float('inf'): raise ValueError('分辨率必须为正数')
    if not 2<=a.classes<=12: raise ValueError('分级数须在 2 到 12 之间')
    if a.breaks: a.classify='custom'
    if a.classify=='custom' and not a.breaks: raise ValueError('指定 --breaks 最小值,断点,...,最大值')
    if len(a.raster)>12: raise ValueError('每组最多 12 景，按年份分批')
    if a.source=='raster' and (a.candidate or a.reference or a.mask):
        raise ValueError('使用 local 或 --zones 指定参考面。单纯裁剪请用 --clip')
    if not (a.csv or a.excel) and (a.join!='auto' or a.value or a.x or a.y or a.sheet):
        raise ValueError('请提供 --excel 或 --csv')
    if a.terrain=='aspect': r['review'].append('坡向为圆周量，表中普通均值和标准差不代表平均方向和方向离散度')
    if a.gcps and len(a.raster)>1: raise ValueError('控制点须逐景配准')
    if a.z_factor!=1 and not a.terrain: raise ValueError('--z-factor 仅用于地形分析')

def prepare_table(a,r,df):
    if df is None: return None
    if a.join=='auto':
        x,y=field(df,'x',a.x),field(df,'y',a.y)
        if bool(x)!=bool(y): raise ValueError('表格只识别到一列坐标，请补全 --x 和 --y')
        if x and y: a.join='points'
        elif a.source!='raster': a.join='zones'
        else: raise ValueError('缺少经纬度列。区域统计表请提供 --zones，分类栅格值关联请明确 --join pixels')
    if a.join=='zones' and a.source=='raster': raise ValueError('分区数据必须指定行政面来源或 --zones')
    if a.join=='pixels' and (a.resampling!='nearest' or a.terrain):
        raise ValueError('分类编码映射仅接受最近邻，不能叠加地形导数')
    r['table']['join']=a.join
    return a.join

def point_data(a,df,crs,r):
    x,y=field(df,'x',a.x),field(df,'y',a.y)
    label=field(df,'label',a.point_label)
    if not x or not y or x==y: raise ValueError('需要两个不同的坐标列')
    value=choose_value(a,df,{x,y,label,field(df,'key',a.csv_id)},False)
    if not a.point_crs:
        if x.casefold() not in ('lon','long','longitude','lng','经度') or y.casefold() not in ('lat','latitude','纬度'):
            raise ValueError('请用 --point-crs 明确 X/Y 坐标系')
        a.point_crs='EPSG:4326'
        r['review'].append('经纬度列按 WGS 84 读取，请确认坐标基准，尤其注意 GCJ-02 和 BD-09')
    src=CRS(a.point_crs)
    sx,sy=numeric(df,x),numeric(df,y)
    if src.is_geographic and ((sx.abs()>180).any() or (sy.abs()>90).any()):
        raise ValueError('点位经纬度超界，请检查坐标列顺序')
    trans=Transformer.from_crs(src,crs,always_xy=True,allow_ballpark=False,only_best=True)
    px,py=trans.transform(sx.to_numpy(),sy.to_numpy(),errcheck=True)
    names=df[label] if label else [str(i+1) for i in range(len(df))]
    pts=gpd.GeoDataFrame({'label':names,'source_x':sx,'source_y':sy},
                         geometry=gpd.points_from_xy(px,py),crs=crs)
    if value:
        pts['value']=numeric(df,value)
        a.value=value
    if label and (df[label].eq('').any() or df[label].duplicated().any()):
        r['review'].append('点位名称为空或重复，请核对唯一标识')
    if pts.geometry.duplicated().any(): r['review'].append('存在同坐标站点，统计逐行保留；图上可能重合')
    r['table'].update(x=x,y=y,point_crs=src.to_string(),label=label,value=value)
    return pts

def stats(z,grid,t,period):
    from rasterio.windows import from_bounds
    rows=[]
    for k,g in z.geometry.items():
        window=from_bounds(*g.bounds,transform=t)
        x,y=max(0,int(np.floor(window.col_off))),max(0,int(np.floor(window.row_off)))
        x1=min(grid.shape[-1],int(np.ceil(window.col_off+window.width)))
        y1=min(grid.shape[-2],int(np.ceil(window.row_off+window.height)))
        if x1>x and y1>y:
            inside=geometry_mask([g],(y1-y,x1-x),t*Affine.translation(x,y),invert=True)
        else: inside=None
        for i,layer in enumerate(grid):
            values=layer[y:y1,x:x1][inside] if inside is not None else np.empty(0)
            valid=values[np.isfinite(values)]
            row={'时期':period,'区划代码':k,'区域':z.label[k],'通道':i+1,
                 '区内像元':len(values),'有效像元':len(valid),'无效像元':len(values)-len(valid)}
            if 'value' in z: row['表格指标']=z['value'][k]
            if len(valid): row.update(均值=valid.mean(),最小值=valid.min(),最大值=valid.max(),标准差=valid.std())
            rows.append(row)
    return pd.DataFrame(rows)

def sample(pts,grid,t,period,r,allow):
    rows,cols=rowcol(t,pts.geometry.x,pts.geometry.y)
    rows,cols=np.asarray(rows),np.asarray(cols)
    inside=(rows>=0)&(cols>=0)&(rows<grid.shape[1])&(cols<grid.shape[2])
    frame=pd.DataFrame({'时期':period,'点位':pts.label,'原始X':pts.source_x,'原始Y':pts.source_y})
    if 'value' in pts: frame['表格指标']=pts.value
    for i,band in enumerate(grid):
        v=np.full(len(pts),np.nan)
        v[inside]=band[rows[inside],cols[inside]]
        frame['栅格取值' if len(grid)==1 else 'RGB'[i]]=v
    for key,col in [('zone_codes','相交分区'),('declared_zone','申报分区')]:
        if key in pts: frame[col]=pts[key]
    area=pts.in_area.to_numpy()
    for col in ('栅格取值','R','G','B'):
        if col in frame: frame.loc[~area,col]=np.nan
    inside &= area
    ok=inside & np.isfinite(v)
    frame['匹配状态']=np.where(ok,'有效',np.where(inside,'NoData 或掩膜','超出范围'))
    frame.loc[~area,'匹配状态']='矢量区域外'
    bad=int((~inside).sum())
    n=int((inside&~ok).sum())
    r.setdefault('points',[]).append(dict(period=period,ok=int(ok.sum()),outside=bad,nodata=n))
    if not ok.any() or (bad and not allow):
        raise ValueError(f'{period} 有 {bad} 个点越界、{n} 个点无有效像元，请核对投影、范围和掩膜。部分越界需明确 --allow-outside')
    if bad or n: r['review'].append(f'{period} 仅绘制匹配有效像元的点，未匹配记录保留在表中')
    return frame,pts.loc[ok].copy()

def map_codes(arr,a,df,r):
    if len(arr)!=1: raise ValueError('分类栅格映射须选单个波段')
    valid=np.isfinite(arr)
    ids,ix=np.unique(arr[valid],return_inverse=True)
    if len(ids)>100000 or not np.equal(ids,np.floor(ids)).all():
        raise ValueError('像元关联仅接受整数编码栅格')
    keys=[str(int(x)) for x in ids]
    vals=join(a,df,keys,r)
    arr[valid]=vals.reindex(keys).to_numpy()[ix]

def run(a,r):
    args_ok(a,r)
    out=a.out
    r.update(grids=[],outputs=[],scope='检查栅格配准信息、有效像元、表格关联和写入保真。未独立验证实际定位精度、边界法定效力或数据时效。')
    df=table(a,r) if a.excel or a.csv else None
    method=prepare_table(a,r,df)
    from content import point_membership,checkpoints,units
    if a.point_zone and (method!='points' or a.source=='raster'): raise ValueError('--point-zone 需要点表和区划')
    if method=='points' and len(a.raster)>1: r['review'].append('各期叠加同一张点表，请确认不表示各期实测值')
    zones=overlay=None
    if a.source!='raster':
        from gis import vector
        b=copy(a)
        if method!='zones': b.csv=b.excel=b.value=None
        code=vector(b,r,prepare=True)
        if code: return code
        zones=read(out/'checked.gpkg','districts').set_index('code')
        if method=='zones':
            a.value=b.value
            r['table']['join']='zones'
    if a.clip:
        file,info=copy_vector(a.clip,out/'clip')
        overlay=read(file,a.clip_layer)
        check(overlay)
        r['clip']=info
    names=a.periods.split(',') if a.periods else [Path(p).stem for p in a.raster]
    if len(names)!=len(a.raster) or len(set(names))!=len(names) or any(not n.strip() for n in names):
        raise ValueError('每期需要一个不同的名称，请用 --periods 指定')
    base=None
    samples=[]; area_stats=[]; maps=[]; summaries=[]
    total=0
    for index,(path,period) in enumerate(zip(a.raster,names),1):
        arr,aff,crs,info=read_grid(path,a,r)
        r['grids'].append(info)
        if a.checkpoints: checkpoints(a,r)
        if index==len(names) and len(arr)==1: units(a,r)
        if len(arr)==3 and a.raster_unit: raise ValueError('RGB 不使用标量单位')
        arr,base,warped=align(arr,aff,crs,a,base)
        t,crs,w,h=base
        info['warped']=warped
        total+=arr.size
        if total>a.max_cells: raise ValueError('多期格网总量超限，请分组或调整 --max-cells')
        if index==1:
            if zones is not None: zones=transform(zones,crs)
            if overlay is not None: overlay=transform(overlay,crs)
            use=np.ones((h,w),bool)
            for z in (zones,overlay):
                if z is not None:
                    use &= geometry_mask(z.geometry,(h,w),t,invert=True)
            if not use.any(): raise ValueError('研究区与栅格无共同像元中心')
            iy,ix=np.flatnonzero(use.any(axis=1)),np.flatnonzero(use.any(axis=0))
            y0,x0=int(np.min(iy)),int(np.min(ix))
            box=(slice(y0,int(np.max(iy))+1),slice(x0,int(np.max(ix))+1))
            del iy,ix
            use=use[box]
            target=t*Affine.translation(x0,y0)
            pts=point_data(a,df,crs,r) if method=='points' else None
            if pts is not None: point_membership(pts,df,zones,overlay,a,r)
            r['grid']=dict(crs=crs.to_string(),height=use.shape[0],width=use.shape[1],transform=list(target)[:6],
                           resampling=a.resampling,terrain=a.terrain,z_factor=a.z_factor,nodata_override=a.nodata)
        if a.terrain: arr=terrain(arr,t,crs,a)
        arr=arr[(slice(None),)+box].copy()
        arr[:,~use]=np.nan
        valid=np.isfinite(arr).all(axis=0)
        arr[:,~valid]=np.nan
        if not valid.any(): raise ValueError(f'{period} 对齐后无有效数据，请核对各图层范围')
        if maps and len(arr)!=len(maps[0][1]): raise ValueError('多期图不能混合单通道和 RGB')
        if len(arr)==3 and (a.classify!='continuous' or a.palette):
            raise ValueError('RGB 不支持标量分级或调色板，请选择单一波段')
        if method=='pixels': map_codes(arr,a,df,r)
        display_points=None
        if pts is not None:
            sample_df,display_points=sample(pts,arr,target,period,r,a.allow_outside)
            samples.append(sample_df)
        if zones is not None:
            stat=stats(zones,arr,target,period)
            if (stat['有效像元']==0).any(): r['review'].append(f'{period} 有分区不含有效像元，统计留空')
            area_stats.append(stat)
        maps.append((period,arr,display_points))
        filename='processed.tif' if len(names)==1 else f'processed_{index:02d}.tif'
        digest=save_grid(out/filename,arr,target,crs,r.get('output_unit',''))
        r['outputs'].append(dict(period=period,file=filename,sha256=digest,valid=int(valid.sum()),
                                 masked=int((~valid).sum())))
        for j,band in enumerate(arr,1):
            v=band[valid]
            summaries.append(dict(时期=period,通道=j,有效像元=len(v),无效像元=int((~valid).sum()),
                                  最小值=v.min(),最大值=v.max(),均值=v.mean(),标准差=v.std()))
    frames={'格网统计':pd.DataFrame(summaries)}
    if samples:
        frames['点位取值']=pd.concat(samples,ignore_index=True)
        pts.to_file(out/'points.gpkg',layer='stations',index=False,driver='GPKG')
    if area_stats: frames['分区统计']=pd.concat(area_stats,ignore_index=True)
    if len(maps)==2 and len(maps[0][1])==1 and a.terrain!='aspect':
        delta=maps[1][1]-maps[0][1]
        if np.isfinite(delta).any():
            r['difference']=dict(expression='second - first',description=f'{names[1]} − {names[0]}',valid=int(np.isfinite(delta).sum()),mean=float(np.nanmean(delta)),
                sha256=save_grid(out/'difference.tif',delta,target,crs,r.get('output_unit','')))
        else: r['review'].append('两期无共同有效像元，未计算差值')
    frames['处理说明']=pd.DataFrame({'项目':['栅格来源','表格来源','坐标系','重采样','统计规则','空间范围','分期顺序','复核提示'],
        '说明':['、'.join(k['file'] for k in r['grids']),r.get('table',{}).get('file','无'),crs.to_string(),a.resampling,
        '像元中心落入分区，排除 NoData，标准差按总体计算','首景分析格网及裁剪掩膜内','、'.join(names),'；'.join(r['review']) or '仅验证输入与输出的一致性']})
    if 'difference' in r:
        change=r['difference']
        frames['处理说明'].loc[len(frames['处理说明'])]=['差值方向',change['description']]
        frames['处理说明'].loc[len(frames['处理说明'])]=['共同有效像元',change['valid']]
        frames['处理说明'].loc[len(frames['处理说明'])]=['平均差值',change['mean']]
    for key,val in [('栅格结果单位',r.get('output_unit')),('表格年份',r.get('table',{}).get('year')),('表格指标',a.legend or a.value)]:
        if val: frames['处理说明'].loc[len(frames['处理说明'])]=[key,val]
    from raster_page import render
    render(a,r,maps,target,crs,zones,overlay)
    frames['处理说明'].loc[7,'说明']='、'.join(r['review']) or '仅验证输入与输出的一致性'
    if 'class_counts' in r: frames['分级核对']=pd.DataFrame(r['class_counts'])
    workbook(out/'statistics.xlsx',frames)
    r['status']='REVIEW' if r['review'] else 'MATCH'
    return 0
