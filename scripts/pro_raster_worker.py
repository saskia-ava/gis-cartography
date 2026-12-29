"""Imported only from the licensed ArcGIS Pro worker."""
from pathlib import Path
from xml.sax.saxutils import escape
import gc,json

def add_feature(api,m,package,table,expected):
    with api.EnvManager(workspace=str(package)):
        name,=[x for x in api.ListFeatureClasses() if x.split('.')[-1].lower()==table]
    layer=m.addDataFromPath(str(package/name))
    if layer.isBroken or int(api.management.GetCount(layer)[0])!=expected:
        raise RuntimeError(f'图层 {table} 数量不符或断链')
    return layer

def make(api,seed,folder,job,seed_project,rectangle):
    original=seed_project(api,seed,folder)
    original.saveACopy(str(folder/'map.aprx'))
    del original
    p=api.mp.ArcGISProject(str(folder/'map.aprx'))
    p.homeFolder=str(folder)
    api.management.CreateFileGDB(str(folder),'work.gdb')
    p.defaultGeodatabase=str(folder/'work.gdb')
    names=[]
    taken={m.name for m in p.listMaps()}|{l.name for l in p.listLayouts()}
    for i,item in enumerate(job['items'],1):
        name=f'GIS Raster {i:02d}'
        while name in taken: name+=' (copy)'
        names.append(name)
        m=p.createMap(name,'MAP')
        for layer in m.listLayers():
            if not layer.isGroupLayer: m.removeLayer(layer)
        for layer in m.listLayers(): m.removeLayer(layer)
        source=folder.parent/item['file']
        m.spatialReference=api.Describe(str(source)).spatialReference
        raw=m.addDataFromPath(str(source))
        raw.name='Analysis values'
        raw.visible=False
        display=m.addDataFromPath(str(folder/item['display']))
        display.name='Display RGB'
        if job['zones']:
            z=add_feature(api,m,folder.parent/'checked.gpkg','districts',job['zones'])
            s=z.symbology
            s.updateRenderer('SimpleRenderer')
            s.renderer.symbol.color={'RGB':[255,255,255,0]}
            s.renderer.symbol.outlineColor={'RGB':[18,54,72,100]}
            z.symbology=s
        if item['points']:
            layer=add_feature(api,m,folder/f'points_{i}.gpkg','sites',item['points'])
            s=layer.symbology
            s.updateRenderer('SimpleRenderer')
            s.renderer.symbol.color={'RGB':[223,85,46,100]}
            s.renderer.symbol.size=8
            layer.symbology=s
            if layer.supports('SHOWLABELS') and layer.listLabelClasses():
                cls=layer.listLabelClasses()[0]
                cls.expression='$feature["label"]'+(' + "  " + Text($feature["value"])' if item['value'] else '')
                cls.visible=True
                layer.showLabels=True
        lyt=p.createLayout(12,8,'INCH',name)
        frame=lyt.createMapFrame(rectangle(api,.5,.7,11,6.4),m,'Raster frame')
        frame.camera.setExtent(api.Describe(str(source)).extent)
        frame.camera.scale*=1.04
        m.defaultCamera=frame.camera
        p.createTextElement(lyt,api.Point(.5,7.32),'POINT',escape(job['title']+'  /  '+item['name']),19,'Microsoft YaHei','Regular')
        p.createTextElement(lyt,api.Point(.5,.29),'POINT',escape(job['credit']),9,'Microsoft YaHei','Regular')
        lyt.createMapSurroundElement(rectangle(api,.65,.84,1.9,.25),'SCALE_BAR',frame)
    p.save()
    return names

def run(api,seed,folder,seed_project,rectangle):
    job=json.loads((folder/'job.json').read_text(encoding='utf-8'))
    names=make(api,seed,folder,job,seed_project,rectangle)
    gc.collect()
    p=api.mp.ArcGISProject(str(folder/'map.aprx'))
    for i,(item,name) in enumerate(zip(job['items'],names),1):
        layout,=[l for l in p.listLayouts() if l.name==name]
        frame,=layout.listElements('MAPFRAME_ELEMENT','Raster frame')
        layers=frame.map.listLayers()
        if any(x.isBroken for x in layers): raise RuntimeError('ArcGIS 工程回读断链')
        paths={Path(x.dataSource).resolve() for x in layers if x.isRasterLayer}
        if paths!={folder.parent/item['file'],folder/item['display']}: raise RuntimeError('栅格路径不符')
        counts=sorted(int(api.management.GetCount(x)[0]) for x in layers if x.isFeatureLayer)
        if counts!=sorted(x for x in [item['points'],job['zones']] if x): raise RuntimeError('回读要素数不符')
        layout.exportToPDF(str(folder/f'layout_{i}.pdf'),resolution=job['dpi'])
    return dict(reopened=True,layouts=names,features=sum(x['points'] for x in job['items'])+job['zones'])

