"""Optional companion ArcGIS Pro project. Portable publication pages use the common renderer."""
from pathlib import Path
import rasterio as rio
import numpy as np
from sources import sha,write
from engines import worker

def project(a,r,maps,t,crs,zones,overlay,cmap,norm):
    from raster_page import pixels
    cfg=r['engine']
    folder=a.out.resolve()/'pro'
    folder.mkdir()
    seed=Path(cfg['template'])
    inputs={seed:sha(seed)}
    items=[]
    for i,(name,arr,pts) in enumerate(maps,1):
        path=folder/f'display_{i}.tif'
        rgba=pixels(arr,r,cmap,norm)
        # Keep the analytical GeoTIFF as a separate editable layer, not an RGB replacement.
        rgba[rgba[:,:,3]==0]=[230,239,237,255]
        with rio.open(path,'w',driver='GTiff',photometric='RGB',dtype='uint8',width=arr.shape[2],
                      height=arr.shape[1],count=3,crs=crs,transform=t,compress='deflate') as out:
            out.write(np.moveaxis(rgba[:,:,:3],-1,0))
        row=dict(name=name,file=r['outputs'][i-1]['file'],display=path.name,points=0)
        inputs[folder.parent/row['file']]=r['outputs'][i-1]['sha256']
        if pts is not None:
            pts.to_file(folder/f'points_{i}.gpkg',layer='sites',driver='GPKG',index=False)
            row.update(points=len(pts),value='value' in pts)
        items.append(row)
    if zones is not None:
        inputs[folder.parent/'checked.gpkg']=r['output_sha256']
    write(folder/'job.json',dict(items=items,zones=0 if zones is None else len(zones),
                                dpi=a.dpi,title=a.title or 'GIS raster',credit=r.get('raster_issuer') or 'Local raster'))
    try:
        result=worker(Path(cfg['python']),'raster',seed,folder,timeout=1200)
        if not result.get('reopened') or len(result['layouts'])!=len(items) or not (folder/'map.aprx').stat().st_size:
            raise RuntimeError('ArcGIS Pro 栅格工程回读未通过')
        for i in range(1,len(items)+1):
            with (folder/f'layout_{i}.pdf').open('rb') as f:
                if f.read(5)!=b'%PDF-': raise RuntimeError('ArcGIS 布局 PDF 无效')
        cfg.update(result,aprx='pro/map.aprx',pages='Python',template_sha256=inputs[seed])
    except (RuntimeError,ValueError,OSError) as exc:
        folder.rename(a.out/'pro-incomplete')
        if a.engine!='auto' or a.template: raise
        cfg.update(selected='python',reason=f'ArcGIS 栅格工程导出失败，已退回开源引擎：{exc}')
    finally:
        if any(sha(p)!=digest for p,digest in inputs.items()):
            raise RuntimeError('制图期间输入模板或已校验数据文件发生变化')

