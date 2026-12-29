"""ArcGIS Pro-only process. Standard library + ArcPy, no changes to source projects."""
from pathlib import Path
import hashlib
import json
import sys
import gc
from xml.sax.saxutils import escape


def probe(api):
    info = api.GetInstallInfo()
    license_name = api.ProductInfo()
    version = info.get('Version','')
    if (not hasattr(api, 'mp') or tuple(map(int,version.split('.')[:2])) < (3, 3)
            or license_name not in ('ArcView','ArcEditor','ArcInfo','Basic','Standard','Advanced')):
        raise RuntimeError(f'需要 ArcGIS Pro 3.3+ 的有效许可，当前 {version} / {license_name}')
    return dict(version=version, license=license_name, install=info.get('InstallDir',''))


def rectangle(api,x,y,w,h):
    return api.Polygon(api.Array([api.Point(a,b) for a,b in
        [(x,y),(x,y+h),(x+w,y+h),(x+w,y),(x,y)]]))


def style(layer, job):
    def paint(symbol, color):
        symbol.color={'RGB':[int(color[i:i+2],16) for i in (1,3,5)]+[100]}
        symbol.outlineColor={'RGB':[32,73,89,100]}
        symbol.outlineWidth=0.45

    sym = layer.symbology
    if job['metric']:
        colors=['#e1efe0','#8ed4bf','#38acaa','#10758a','#103754']
        n=min(5,len(set(job['values'].values())))
        if n<2:
            raise ValueError('专题值全部相同')
        sym.updateRenderer('GraduatedColorsRenderer')
        sym.renderer.classificationField='value'
        sym.renderer.classificationMethod='EqualInterval'
        sym.renderer.breakCount=n
        breaks=sym.renderer.classBreaks
        if len(breaks)!=n:
            raise RuntimeError('ArcGIS 分级数量不符')
        for i,item in enumerate(breaks):
            paint(item.symbol,colors[round(i*4/(n-1))])
        layer.name=job['metric']
    else:
        sym.updateRenderer('UniqueValueRenderer')
        sym.renderer.fields=['code']
        seen=set()
        for group in sym.renderer.groups:
            for item in group.items:
                k=str(item.values[0][0])
                paint(item.symbol,job['colors'][k])
                item.label=job['labels'][k]
                seen.add(k)
        if seen!=set(job['labels']):
            raise RuntimeError('ArcGIS 唯一值分组不完整')
        layer.name='行政区界'
    layer.symbology=sym
    if layer.supports('SHOWLABELS'):
        classes=layer.listLabelClasses()
        if classes:
            classes[0].expression='$feature["label"]'
            classes[0].visible=True
            layer.showLabels=True


def seed_project(api, source, folder):
    if source.suffix.lower()=='.aptx':
        unpack=folder/'template'
        api.management.ExtractPackage(str(source),str(unpack))
        choices=list(unpack.rglob('*.aprx'))
        if len(choices)!=1:
            raise RuntimeError('模板中未找到唯一的 .aprx，请改用已保存的空白 .aprx')
        source=choices[0]
    if source.suffix.lower()!='.aprx' or not source.is_file():
        raise ValueError('需要可用的 .aprx 或 .aptx')
    return api.mp.ArcGISProject(str(source))


def make_project(api, seed, folder, gpkg, job):
    original=seed_project(api,seed,folder)
    dest=folder/'map.aprx'
    original.saveACopy(str(dest))
    del original
    project=api.mp.ArcGISProject(str(dest))
    if project.isReadOnly:
        raise RuntimeError('新工程被锁定')
    project.homeFolder=str(folder)
    api.management.CreateFileGDB(str(folder),'work.gdb')
    project.defaultGeodatabase=str(folder/'work.gdb')
    used={m.name for m in project.listMaps()} | {l.name for l in project.listLayouts()}
    name='GIS Cartography'
    i=1
    while name in used:
        i+=1
        name=f'GIS Cartography {i}'
    m=project.createMap(name,'MAP')
    for existing in m.listLayers():
        if not existing.isGroupLayer:
            m.removeLayer(existing)
    for existing in m.listLayers():
        m.removeLayer(existing)
    with api.EnvManager(workspace=str(gpkg)):
        candidates=[c for c in api.ListFeatureClasses() if c.split('.')[-1].lower()=='districts']
    if len(candidates)!=1:
        raise RuntimeError('ArcGIS 未能识别 GeoPackage 的 districts 面图层')
    layer=m.addDataFromPath(str(gpkg/candidates[0]))
    if layer.isBroken or not layer.isFeatureLayer:
        raise RuntimeError('无法加载已核验的面数据')
    sr=api.SpatialReference()
    sr.loadFromString(job['wkt'])
    if sr.type!='Projected':
        raise RuntimeError('无法载入局部等积投影')
    m.spatialReference=sr
    style(layer,job)
    layout=project.createLayout(12,8,'INCH',name)
    show_key=bool(job['metric']) or len(job['labels'])<=18
    frame=layout.createMapFrame(rectangle(api,.43,.85,8.62 if show_key else 11.14,6.13),m,'Districts')
    frame.camera.setExtent(frame.getLayerExtent(layer,False,True))
    frame.camera.scale*=1.10
    m.defaultCamera=frame.camera
    def label(x,y,text,size,width,element):
        el=project.createTextElement(layout,api.Point(x,y),'POINT',escape(str(text)),size,
                                     'Microsoft YaHei','Regular',name=element)
        el.setAnchor('BOTTOM_LEFT_CORNER')
        el.elementPositionX=x
        el.elementPositionY=y
        if el.elementWidth>width:
            el.textSize=max(6,size*width/el.elementWidth*.98)
        if el.elementWidth>width+.01:
            raise RuntimeError(f'文字过长，请精简 {element}')
    label(.43,7.22,job['title'],22,10.2,'Title')
    label(.43,.26,job['credit']+'   /   '+job['version'],8.5,7.42,'Source')
    label(8.05,.26,('需复核  /  ' if job['review'] else '')+job['mode']+'  ·  LAEA',8,3.52,'QA')
    if show_key:
        key=layout.createMapSurroundElement(rectangle(api,9.27,1.02,2.38,5.75),'LEGEND',frame,
                                             name='District legend')
        key.fittingStrategy='AdjustFontSize'
        if key.isOverflowing:
            raise RuntimeError('图例内容溢出，请精简图层或字段名')
    north=layout.createMapSurroundElement(api.Point(11.25,7.48),'NORTH_ARROW',frame,name='North')
    north.elementWidth=.26
    north.setAnchor('CENTER_POINT')
    north.elementPositionX=11.25
    north.elementPositionY=7.48
    layout.createMapSurroundElement(rectangle(api,.55,.98,1.86,.28),'SCALE_BAR',frame,name='Scale')
    project.save()
    return name


def verify_export(api, folder, name, gpkg, job):
    p=api.mp.ArcGISProject(str(folder/'map.aprx'))
    layout,=[x for x in p.listLayouts() if x.name==name]
    frame,=layout.listElements('MAPFRAME_ELEMENT','Districts')
    layer,=[x for x in frame.map.listLayers() if x.isFeatureLayer]
    if layer.isBroken or Path(layer.dataSource).parent.resolve()!=gpkg.resolve():
        raise RuntimeError('工程回读发现图层断链或引用了其他数据')
    if frame.map.spatialReference.type!='Projected':
        raise RuntimeError('工程回读时投影丢失')
    fields=['code','label','SHAPE@']+(['value'] if job['metric'] else [])
    found=set()
    with api.da.SearchCursor(layer,fields) as rows:
        for row in rows:
            k=row[0]
            if (k in found or k not in job['labels'] or row[1]!=job['labels'][k]
                    or row[2] is None or not row[2].pointCount
                    or (job['metric'] and row[3]!=job['values'][k])):
                raise RuntimeError(f'ArcGIS 回读字段或几何异常，代码 {k}')
            found.add(k)
    if found!=set(job['labels']):
        raise RuntimeError('工程区划代码不完整')
    renderer=layer.symbology.renderer
    expected='GraduatedColorsRenderer' if job['metric'] else 'UniqueValueRenderer'
    if renderer.type!=expected:
        raise RuntimeError('工程符号类型与预期不符')
    layout.exportToPDF(str(folder/'map.pdf'),resolution=job.get('dpi',300))
    layout.exportToPNG(str(folder/'map.png'),resolution=job.get('dpi',300))
    return dict(features=len(found),reopened=True,layout=name,renderer=expected)


def build(api,seed,folder):
    gpkg=folder.parent/'checked.gpkg'
    job=json.loads((folder/'job.json').read_text(encoding='utf-8'))
    digest=hashlib.sha256()
    with gpkg.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):
            digest.update(chunk)
    if digest.hexdigest()!=job['checked_sha256']:
        raise RuntimeError('边界文件和校验记录不一致')
    name=make_project(api,seed,folder,gpkg,job)
    gc.collect()
    return verify_export(api,folder,name,gpkg,job)


if __name__=='__main__':
    try:
        import arcpy
        result=probe(arcpy)
        if sys.argv[1]=='build':
            result.update(build(arcpy,Path(sys.argv[2]),Path(sys.argv[3])))
        elif sys.argv[1]=='raster':
            sys.path.insert(0,str(Path(__file__).resolve().parent))
            from pro_raster_worker import run
            result.update(run(arcpy,Path(sys.argv[2]),Path(sys.argv[3]),seed_project,rectangle))
        print('GIS_RESULT='+json.dumps(result,ensure_ascii=True))
    except Exception as exc:
        print('GIS_RESULT='+json.dumps({'error':str(exc) or type(exc).__name__},ensure_ascii=True))
        sys.exit(1)
