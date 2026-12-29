"""Windows acceptance test. Requires real ArcGIS Pro. Deliberately cannot fall back."""
import argparse
from pathlib import Path
import subprocess
import json
import sys

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--template',type=Path)
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    launch=[sys.executable,str(Path(__file__).resolve().parents[1]/'scripts'/'run.py'),'--engine','arcpy']
    if args.template:
        launch.extend(['--template',str(args.template.resolve())])
    subprocess.run(launch+['--doctor'],check=True)
    root=args.out.resolve()
    root.mkdir(parents=True,exist_ok=False)
    raw=root/'sample.geojson'
    values=root/'sample.csv'
    values.write_text('code,score\n01,15.5\n02,26.5\n03,42.5\n04,38.0\n',encoding='utf-8')
    features=[]
    for n in range(4):
        x,y=114+0.25*(n%2),22+0.25*(n//2)
        ring=[[x,y],[x+.25,y],[x+.25,y+.25],[x,y+.25],[x,y]]
        features.append(dict(type='Feature',geometry=dict(type='Polygon',coordinates=[ring]),
            properties=dict(code=f'{n+1:02d}',label='测试区'+str(n+1))))
    raw.write_text(json.dumps(dict(type='FeatureCollection',features=features)),encoding='utf-8')
    for mode in ['category','thematic']:
        dest=root/mode
        command=launch+['local','--reference',str(raw),'--id','code','--name','label','--out',str(dest),
                        '--title','模拟格网 · 仅用于测试','--issuer','Synthetic data','--version','v2 test']
        if mode=='thematic':
            command+=['--csv',str(values),'--value','score','--legend','模拟分值']
        subprocess.run(command,check=True)
        r=json.loads((dest/'report.json').read_text(encoding='utf-8'))
        cfg=r['engine']
        if (cfg['selected']!='arcpy' or not cfg.get('reopened') or cfg.get('features')!=4
                or not r['within_limits'] or not all((dest/f).is_file() for f in
                    ['pro/map.aprx','map.pdf','map.png','preview.png','checked.gpkg'])):
            raise RuntimeError('ArcGIS Pro 实机验收失败：'+mode)
    # End-to-end raster test under the real licensed worker, never a fallback.
    grid=root/'demo.asc'
    grid.write_text('ncols 4\nnrows 4\nxllcorner 500000\nyllcorner 2000000\ncellsize 10\nNODATA_value -9999\n'
                    '1 2 3 4\n5 6 7 8\n9 10 11 12\n13 14 15 16\n',encoding='ascii')
    pts=root/'points.csv'
    pts.write_text('X,Y,value\n500005,2000005,4\n500035,2000035,9\n',encoding='ascii')
    dest=root/'raster'
    subprocess.run(launch+['raster','--raster',str(grid),'--source-crs','EPSG:32650',
                    '--csv',str(pts),'--point-crs','EPSG:32650','--out',str(dest)],check=True)
    result=json.loads((dest/'report.json').read_text(encoding='utf-8'))
    if (result['engine'].get('selected')!='arcpy' or not result['engine'].get('reopened')
            or result['points'][0]['ok']!=2 or not (dest/'pro/layout_1.pdf').is_file()):
        raise RuntimeError('ArcGIS Pro 栅格验收失败')
    print('ArcGIS Pro OK:',root)

if __name__=='__main__':
    main()
