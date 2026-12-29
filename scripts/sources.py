"""Official releases, project catalogues, immutable per-run snapshots."""
from pathlib import Path
from datetime import datetime, timezone
import json, hashlib, re, shutil, subprocess, time, zipfile
from urllib.parse import urlsplit, urlencode
import geopandas as gpd

HK = "https://www.had.gov.hk/psi/hong-kong-administrative-boundaries/hksar_18_district_boundary.json"
EU = "https://gisco-services.ec.europa.eu/distribution/v2/nuts/geojson/NUTS_RG_20M_2024_4326_LEVL_{}.geojson"
US = "https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_{}_500k.zip"

def sha(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def write(path, data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')

def download(url, target, params=None):
    u=urlsplit(url)
    if u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment:
        raise ValueError('仅接受不含凭据和查询串的 HTTPS 直链')
    if params: url+="?"+urlencode(params)
    # Fixed URL, no redirects. Use the system TLS trust store and proxy settings.
    for i in range(3):
        p=subprocess.run(['curl','-q','--proto','=https','--fail','--silent','--max-time','100',
            '--connect-timeout','15','--max-filesize','209715200','-w','%{http_code}',
            '-o',str(target),url],capture_output=True,text=True)
        if p.returncode==0 and p.stdout=='200':
            return
        time.sleep(i+1)
    raise ValueError(f'{u.hostname} 下载失败 (HTTP {p.stdout}, curl {p.returncode})，核对网络或改用已核验的本地副本')

def copy_vector(origin, folder, digest=None):
    folder.mkdir()
    url = origin.startswith('https://')
    src=Path(urlsplit(origin).path) if url else Path(origin).expanduser()
    ext=src.suffix.lower()
    if ext not in ('.json','.geojson','.gpkg','.shp','.zip') or (url and ext=='.shp'):
        raise ValueError('仅支持 GeoJSON、GPKG、本地 SHP 或含单个 Shapefile 的 ZIP')
    dst=folder/('raw'+ext)
    if url:
        download(origin,dst)
    else:
        if not src.is_file():
            raise ValueError(f'找不到输入文件 {src}')
        if ext=='.gpkg' and Path(str(src)+'-wal').exists():
            raise ValueError('先关闭写入中的 GeoPackage 并完成保存')
        shutil.copyfile(src,dst)
        if ext=='.shp':
            for f in src.parent.iterdir():
                if f.stem==src.stem and f.suffix.lower() in ('.prj','.dbf','.shx','.cpg'):
                    shutil.copyfile(f,dst.with_suffix(f.suffix.lower()))
            if not all(dst.with_suffix(e).is_file() for e in ('.dbf','.shx','.prj')):
                raise ValueError('Shapefile 缺少必要的 .dbf/.shx/.prj')
    info={'location':origin,'retrieved_utc':stamp(),'files':{p.name:sha(p) for p in folder.iterdir()}}
    if digest and info['files'][dst.name]!=digest.lower():
        raise ValueError('SHA-256 与指定版本不符，拒绝使用')
    write(folder/'manifest.json',info)
    if ext=='.zip':
        with zipfile.ZipFile(dst) as z:
            entries=z.infolist()
            if len(entries)>150 or sum(i.file_size for i in entries)>600_000_000:
                raise ValueError('压缩包超出限制')
            if sum(i.filename.lower().endswith('.shp') for i in entries)!=1:
                raise ValueError('压缩包须只含一组 Shapefile')
        if not any(i.filename.lower().endswith('.prj') for i in entries):
            raise ValueError('压缩包缺少 .prj')
    return dst,info

def read(dst,layer=None):
    if dst.suffix=='.gpkg' and not layer and len(gpd.list_layers(dst))!=1:
        raise ValueError('GeoPackage 包含多层，请指定图层名')
    return gpd.read_file(dst,layer=layer,engine='pyogrio')

def source(a):
    src=a.source
    if src=='hk':
        cfg=dict(path=HK,issuer='香港特別行政區政府民政事務總署',version='HAD   /   下载快照 '+stamp()[:10],
                 id='地區號碼',name='地區',title='香港十八区行政界线（含海域）',expected=18)
    elif src.startswith('nuts') and src[-1] in '123' and len(src)==5:
        if not a.country or len(a.country)!=2:
            raise ValueError('NUTS 需 --country 两位 GISCO 代码（如 DE）')
        cfg=dict(path=EU.format(src[-1]),issuer='Eurostat GISCO · 行政边界 © EuroGeographics',version='NUTS 2024 · 1:20M',
                 id='NUTS_ID',name='NAME_LATN',title=f'{a.country.upper()}  /  NUTS {src[-1]}',
                 usage='仅非商业用途。出版物引言及图例标明行政边界版权 © EuroGeographics。')
    elif src in ('us48','us-counties'):
        county=src=='us-counties'
        if county and (not a.state or len(a.state)!=2 or not a.state.isdigit()):
            raise ValueError('县图需 --state 两位州 FIPS，如 06')
        cfg=dict(path=US.format('county' if county else 'state'),issuer='U.S. Census Bureau',
                 version='2024 · 1:500,000',id='GEOID',name='NAME',
                 title=f'US counties  /  FIPS {a.state}' if county else 'Contiguous United States + DC')
        if not county: cfg['expected']=49
    elif src=='local':
        cfg=dict(path=a.reference,issuer=a.issuer,version=a.version,id=a.id,name=a.name,title=a.title or '区域边界',layer=a.layer)
    elif a.catalog:
        cat=Path(a.catalog).resolve()
        cfg=json.loads(cat.read_text(encoding='utf-8'))[src]
        if not cfg['path'].startswith('https://'):
            cfg['path']=str((cat.parent/cfg['path']).resolve())
        cfg.setdefault('title',src)
    else:
        raise ValueError('未知来源，请指定 --catalog 或使用 local')
    if not all(cfg.get(k) for k in ('issuer','version','id','path')):
        raise ValueError('请注明来源、版本、区划代码字段和原始数据路径')
    return cfg

def arcgis(cfg,folder,pin):
    """Public ArcGIS REST polygon layer, read only; reject incomplete responses."""
    folder.mkdir()
    url=cfg['path'].rstrip('/')
    if not re.search(r'/(MapServer|FeatureServer)/[0-9]+$',url):
        raise ValueError('必须给出 ArcGIS REST 数字图层地址')
    download(url,folder/'layer.json',{'f':'json'})
    meta=json.loads((folder/'layer.json').read_bytes())
    if meta.get('geometryType')!='esriGeometryPolygon' or 'geojson' not in meta.get('supportedQueryFormats','').lower():
        raise ValueError('此服务缺少可查询的 GeoJSON 面图层')
    fields={x['name'] for x in meta['fields']}
    cols=[cfg['id']]+([cfg['name']] if cfg.get('name') else [])
    if not set(cols)<=fields: raise ValueError('服务字段与目录不一致')
    where='1=1'
    if 'filter' in cfg:
        field,value=cfg['filter']
        if field not in fields or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*',field):
            raise ValueError('过滤字段不合法')
        if not isinstance(value,(int,str)): raise ValueError('仅支持整数或字符串精确匹配')
        where=field+'='+(str(value) if isinstance(value,int) else "'"+value.replace("'","''")+"'")
    download(url+'/query',folder/'count.json',dict(where=where,returnCountOnly='true',f='json'))
    n=json.loads((folder/'count.json').read_bytes()).get('count',0)
    if not 0<n<=int(meta.get('maxRecordCount',1000)):
        raise ValueError('记录为空或超过单次服务限制，按行政区筛选或改用官方完整文件')
    dst=folder/'raw.geojson'
    download(url+'/query',dst,dict(where=where,outFields=','.join(cols),returnGeometry='true',outSR=4326,f='geojson'))
    obj=json.loads(dst.read_bytes())
    if obj.get('type')!='FeatureCollection' or obj.get('exceededTransferLimit') or len(obj.get('features',[]))!=n:
        raise ValueError('服务返回不完整，拒绝出图')
    info=dict(location=url,retrieved_utc=stamp(),count=n,where=where,files={x.name:sha(x) for x in folder.iterdir()})
    if pin and info['files'][dst.name]!=pin.lower(): raise ValueError('原始 GeoJSON 指纹与预期不符')
    write(folder/'manifest.json',info)
    return dst,info

def reference(a,out):
    cfg=source(a)
    pin=a.sha256 or cfg.get('sha256')
    if cfg.get('type')=='arcgis':
        p,info=arcgis(cfg,out/'reference',pin)
    else:
        p,info=copy_vector(cfg['path'],out/'reference',pin)
    df=read(p,cfg.get('layer'))
    if a.source.startswith('nuts') and cfg['path'].startswith(EU.split('{')[0]):
        df=df[df.CNTR_CODE==a.country.upper()]
    elif a.source=='us48':
        df=df[(df.STATEFP.astype(int)<=56)&~df.STATEFP.isin(['02','15'])]
    elif a.source=='us-counties':
        df=df[df.STATEFP==a.state]
    if a.source=='hk' and set(df['地區號碼'])!=set('ABCDEFGHJKLMNPQRST'):
        raise ValueError('香港区划代码与预期不符，检查官方版本')
    if cfg.get('expected') and len(df)!=int(cfg['expected']):
        raise ValueError('要素数与数据目录预期不符')
    if cfg.get('codes') and set(df[cfg['id']].astype(str))!=set(cfg['codes']):
        raise ValueError('区划代码与数据目录预期不符')
    return df,cfg,info
