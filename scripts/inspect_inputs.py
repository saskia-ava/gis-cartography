"""Summarize local input schemas without printing user records or contacting a service."""
import json
from pathlib import Path

RASTER={'.tif','.tiff','.img','.asc','.nc','.nc4','.png','.jpg','.jpeg'}
TABLE={'.xls','.xlsx','.xlsm','.csv'}

def files(path,recursive=False):
    root=Path(path).expanduser()
    if not root.exists(): raise ValueError(f'路径不存在 {root}')
    if root.is_symlink(): raise ValueError('请直接指定实际目录')
    if root.is_file(): return [root]
    import os
    found=[]
    for current,dirs,names in os.walk(root,followlinks=False):
        base=Path(current)
        dirs[:]=sorted(d for d in dirs if not d.startswith('.') and not (base/d).is_symlink()
                       and d not in ('__pycache__','node_modules','venv') and not (base/d/'manifest.json').exists()) if recursive else []
        for name in names:
            f=base/name
            if not name.startswith(('~$','.')) and not f.is_symlink() and f.is_file():
                found.append(f)
                if len(found)>3000: raise ValueError('文件过多，请缩小检索目录')
    return sorted(found)

def discover(a):
    paths=files(a.folder)
    grids=[str(f) for f in paths if f.suffix.lower() in RASTER]
    tabs=[str(f) for f in paths if f.suffix.lower() in TABLE]
    if not a.raster:
        if len(grids)!=1: raise ValueError(f'需要明确 --raster（一次可传多景），候选 {grids}')
        a.raster=grids
    if not (a.excel or a.csv):
        if len(tabs)>1: raise ValueError(f'请用 --excel 明确选择 {tabs}')
        if tabs: a.excel=tabs[0]

def schema(f,header=1):
    ext=f.suffix.lower()
    if ext in TABLE:
        import pandas as pd
        if ext=='.csv': return {'columns':list(pd.read_csv(f,header=header-1,nrows=0).columns)}
        with pd.ExcelFile(f) as book:
            return {'sheets':{k:[str(c) for c in pd.read_excel(book,sheet_name=k,header=header-1,nrows=0).columns] for k in book.sheet_names}}
    if ext in ('.nc','.nc4'):
        from netCDF4 import Dataset
        with Dataset(f) as ds:
            return {'variables':{k:dict(shape=v.shape,axes=v.dimensions) for k,v in ds.variables.items() if v.ndim>=2}}
    if ext in RASTER:
        import rasterio
        with rasterio.open(f) as d:
            return dict(crs=str(d.crs),units=list(d.units),descriptions=list(d.descriptions),bands=d.count,dimensions=[d.width,d.height],transform=list(d.transform)[:6],
                        nodata=str(d.nodata),color=[x.name for x in d.colorinterp],bounds=list(d.bounds))
    if ext in ('.gpkg','.shp','.geojson'):
        import pyogrio
        result={}
        for layer,_ in pyogrio.list_layers(f):
            meta=pyogrio.read_info(f,layer=layer)
            result[layer]=dict(features=meta['features'],fields=meta['fields'].tolist(),crs=meta['crs'])
        return {'layers':result}

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('--inspect',nargs='+',required=True)
    p.add_argument('--header',type=int,default=1)
    p.add_argument('--recursive',action='store_true')
    p.add_argument('--find',nargs='+',help='检索文件名、表头、工作表或图层等元数据')
    a=p.parse_args()
    info={}
    for path in a.inspect:
        for f in files(path,a.recursive):
            try: item=schema(f,a.header)
            except Exception as e: item={'error':str(e)}
            if item and a.find:
                evidence=(str(f)+' '+json.dumps(item,ensure_ascii=False)).casefold()
                hits=[key for key in a.find if key.casefold() in evidence]
                if not hits: continue
                item['matched']=hits
            if item: info[str(f)]=item
    if a.find: info=dict(sorted(info.items(),key=lambda kv:-len(kv[1]['matched'])))
    print(json.dumps(info,ensure_ascii=False,indent=2))
