"""Read local rasters in physical units, align to one grid and keep NoData out of analysis."""
from pathlib import Path
import numpy as np
from affine import Affine
import pandas as pd
import rasterio as rio
from rasterio.warp import calculate_default_transform, reproject, Resampling
from rasterio.transform import from_origin,array_bounds
from pyproj import CRS
from sources import sha

def netcdf(path,a):
    from netCDF4 import Dataset
    with Dataset(path) as ds:
        vars=[k for k,v in ds.variables.items() if v.ndim>=2 and v.name not in ds.dimensions]
        key=a.variable or (vars[0] if len(vars)==1 else None)
        if key not in vars: raise ValueError(f'请用 --variable 选择 NetCDF 变量 {vars}')
        v=ds[key]
        dy,dx=v.dimensions[-2:]
        if dx not in ds.variables or dy not in ds.variables:
            raise ValueError('只接受具有独立 X/Y 坐标轴的规则 NetCDF 网格')
        x,y=[np.array(ds[q][:],dtype=float) for q in (dx,dy)]
        for axis in (x,y):
            if (axis.ndim!=1 or len(axis)<2 or not np.isfinite(axis).all() or
                    axis[1]==axis[0] or not np.allclose(np.diff(axis),np.diff(axis)[0],rtol=.0001)):
                raise ValueError('NetCDF 必须是等间距、单调且有限的规则网格')
        selection=tuple(int(t) for t in a.slice.split(',')) if a.slice else ()
        if len(selection)!=v.ndim-2 or any(t<0 or t>=n for t,n in zip(selection,v.shape)):
            raise ValueError(f'请用 --slice 按顺序给出非空间维度的零基索引 {list(zip(v.dimensions[:-2],v.shape[:-2]))}')
        grid=ds.variables.get(getattr(v,'grid_mapping',''))
        crs=getattr(grid,'crs_wkt',None) or getattr(grid,'spatial_ref',None)
        if not crs and grid is not None and hasattr(grid,'grid_mapping_name'):
            crs=CRS.from_cf({key:grid.getncattr(key) for key in grid.ncattrs()})
        if not crs and dx.lower() in ('longitude','lon') and dy.lower() in ('latitude','lat') and not a.source_crs:
            raise ValueError('经纬度网格缺少大地基准，请核实后用 --source-crs 明确指定')
        if x.size*y.size>a.max_cells: raise ValueError('网格过大，请裁切后再运行或指定 --max-cells')
        arr=np.ma.asarray(v[selection+(slice(None),slice(None))],dtype=float).filled(np.nan)
        if x[0]>x[-1]: arr=arr[:,::-1]
        if y[0]<y[-1]: arr=arr[::-1]
        sx,sy=abs(x[1]-x[0]),abs(y[1]-y[0])
        return arr[None],from_origin(x.min()-sx/2,y.max()+sy/2,sx,sy),crs,dict(variable=key,
            dimensions=list(v.dimensions),selection=selection,units=str(getattr(v,'units','')))

def affine_fit(a):
    t=pd.read_csv(a.gcps)
    u=t[['col','row','x','y']].to_numpy(dtype=float)
    if len(t)<4 or not np.isfinite(u).all(): raise ValueError('需要至少 4 个有效控制点')
    matrix=np.column_stack((u[:,:2]+.5,np.ones(len(u))))
    coef,_,rank,_=np.linalg.lstsq(matrix,u[:,2:],rcond=None)
    if rank<3: raise ValueError('控制点共线')
    affine=Affine(*coef.T.ravel())
    errors=np.linalg.norm((matrix@coef-u[:,2:])@np.linalg.inv(coef[:2]),axis=1)
    if max(errors)>a.gcp_tolerance: raise ValueError(f'控制点最大残差 {max(errors):.3f} px 超限')
    return affine,dict(points=len(u),max_px=float(max(errors)),rmse_px=float(np.mean(errors**2)**.5),
                       sha256=sha(a.gcps))

def read_grid(path,a,report):
    path=Path(path).expanduser().resolve(strict=True)
    suffix=path.suffix.lower()
    if suffix not in ('.tif','.tiff','.img','.asc','.nc','.nc4','.png','.jpg','.jpeg'):
        raise ValueError(f'不支持的栅格格式 {suffix}')
    info=dict(file=path.name,sha256=sha(path))
    if suffix in ('.nc','.nc4'):
        if a.rgb or a.band or a.gcps: raise ValueError('NetCDF 请用 --variable 与 --slice')
        data,aff,crs,details=netcdf(path,a)
        info.update(details)
    else:
        if a.variable or a.slice: raise ValueError('--variable 和 --slice 仅用于 NetCDF')
        with rio.open(path) as ds:
            if ds.driver not in ('GTiff','HFA','AAIGrid','PNG','JPEG','COG'):
                raise ValueError('未识别的实际栅格驱动 '+ds.driver)
            rgb=a.rgb
            if not rgb and not a.band and [v.name for v in ds.colorinterp[:3]]==['red','green','blue']:
                rgb='1,2,3'
            if not rgb and not a.band and ds.count>1:
                raise ValueError(f'有 {ds.count} 个波段，请选 --band 或 --rgb 1,2,3')
            bands=[int(x) for x in rgb.split(',')] if rgb else [a.band if a.band is not None else 1]
            if len(bands)!=(3 if rgb else 1) or not all(1<=x<=ds.count for x in bands):
                raise ValueError('波段编号须从 1 开始，RGB 需 3 个波段')
            crs,aff=ds.crs,ds.transform
            if ds.width*ds.height*len(bands)>a.max_cells:
                raise ValueError('栅格过大，请先裁切，或按内存调整 --max-cells')
            if a.gcps:
                if not aff.is_identity or crs or not a.source_crs:
                    raise ValueError('控制点仅用于无配准图片，且需 --source-crs')
                aff,info['gcps']=affine_fit(a)
                report['review'].append('控制点仿射配准，需用独立检查点验证')
            elif aff.is_identity:
                raise ValueError('没有有效地理变换，请提供世界文件和坐标系，或 --gcps 控制点')
            info['units']=(ds.units[bands[0]-1] or '') if len(bands)==1 else ''
            info.update(driver=ds.driver,bands=bands,nodata=[str(ds.nodatavals[i-1]) for i in bands],
                scales=[ds.scales[i-1] for i in bands],offsets=[ds.offsets[i-1] for i in bands],
                sidecars={Path(f).name:sha(f) for f in ds.files if Path(f)!=path and Path(f).is_file()})
            data=ds.read(bands,masked=True,out_dtype='float64').filled(np.nan)
            if a.nodata is not None: data[data==a.nodata]=np.nan
            for layer,b in zip(data,bands):
                layer*=ds.scales[b-1]
                layer+=ds.offsets[b-1]
    if crs and a.source_crs and not CRS(crs).equals(CRS(a.source_crs),ignore_axis_order=True):
        raise ValueError('--source-crs 与原始 CRS 冲突，不能覆盖已有定义')
    if not crs and not a.source_crs: raise ValueError('栅格 CRS 缺失，核实元数据后使用 --source-crs')
    if not crs: report['review'].append('栅格坐标基准由用户参数提供')
    crs=CRS(crs or a.source_crs)
    n,h,w=data.shape
    if not np.isfinite(tuple(aff)).all() or aff.is_degenerate: raise ValueError('无效仿射变换')
    bounds=array_bounds(h,w,aff)
    if crs.is_geographic and (min(bounds[0],bounds[2]) < -180.00001 or max(bounds[0],bounds[2])>180.00001
            or min(bounds[1],bounds[3]) < -90.00001 or max(bounds[1],bounds[3])>90.00001):
        raise ValueError('经纬度超界，请先处理跨日期变更线或 0–360 经度')
    if suffix in ('.nc','.nc4') and a.nodata is not None: data[data==a.nodata]=np.nan
    data[:,~np.all(np.isfinite(data),axis=0)]=np.nan
    info.update(crs=crs.to_string(),width=w,height=h,affine=list(aff)[:6],
                valid=int(np.isfinite(data[0]).sum()),bounds=list(map(float,bounds)))
    if not info['valid']: raise ValueError('整个输入栅格都是 NoData')
    return data,aff,crs,info

def align(arr,aff,crs,a,grid):
    _,h,w=arr.shape
    if grid is None:
        dst=CRS(a.target_crs or crs)
        if not crs.equals(dst) or not aff.is_rectilinear or aff.a<=0 or aff.e>=0 or a.resolution:
            t,n,m=calculate_default_transform(crs,dst,w,h,*array_bounds(h,w,aff),resolution=a.resolution)
            grid=(t,dst,n,m)
        else: grid=(aff,crs,w,h)
    t,dst,n,m=grid
    if n*m*len(arr)>a.max_cells or min(n,m)<1: raise ValueError('目标栅格尺寸异常，请核对分辨率与投影')
    if (w,h)==(n,m) and aff==t and crs.equals(dst):
        return arr,grid,False
    result=np.full((len(arr),m,n),np.nan,dtype=float)
    reproject(arr,result,src_transform=aff,src_crs=crs,src_nodata=np.nan,
              dst_transform=t,dst_crs=dst,dst_nodata=np.nan,resampling=Resampling[a.resampling])
    return result,grid,True

def save_grid(path,data,t,crs,unit=''):
    with rio.open(path,'w',driver='GTiff',dtype='float64',count=len(data),height=data.shape[1],width=data.shape[2],
                  crs=crs,transform=t,nodata=np.nan,compress='deflate',predictor=3) as ds:
        ds.write(data)
        if unit and len(data)==1: ds.set_band_unit(1,unit)
    with rio.open(path) as ds:
        if unit and ds.units[0]!=unit: raise ValueError('GeoTIFF 回读发现波段单位发生变化')
        if not CRS(ds.crs).equals(crs,ignore_axis_order=True) or not ds.transform.almost_equals(t,precision=1.e-9):
            raise ValueError('GeoTIFF 回读发现格网或 CRS 变化')
        for _,window in ds.block_windows(1):
            rows,cols=window.toslices()
            if not np.array_equal(ds.read(window=window),data[:,rows,cols],equal_nan=True):
                raise ValueError('GeoTIFF 回读像元不一致')
    return sha(path)

def terrain(data,t,crs,a):
    if len(data)!=1 or not crs.is_projected or abs(crs.axis_info[0].unit_conversion_factor-1)>1e-8:
        raise ValueError('地形分析要求以米为单位的投影和单波段 DEM，请指定 --target-crs')
    if min(data.shape[1:])<3: raise ValueError('DEM 尺寸不足')
    dy,dx=np.gradient(data[0]*a.z_factor,-t.e,t.a)
    slope=np.arctan(np.hypot(dx,dy))
    aspect=np.arctan2(-dx,dy)%(2*np.pi)
    shade=np.sin(np.pi/4)*np.cos(slope)+np.cos(np.pi/4)*np.sin(slope)*np.cos(np.deg2rad(315)-aspect)
    results={'slope':np.degrees(slope),'aspect':np.where(slope>1e-12,np.degrees(aspect),np.nan),
             'hillshade':255*np.clip(shade,0,1)}
    result=results[a.terrain]
    result[~np.isfinite(data[0])]=np.nan
    return result[None]

