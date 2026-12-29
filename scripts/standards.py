"""Shared cartographic checks. Keep visual risks separate from spatial evidence."""
from pathlib import Path
import math
import numpy as np
from pyproj import Transformer
from PIL import Image
from print_proof import evaluate, lut, MATRICES
from sources import sha, write

def center_scale(crs,x,y,width):
    """Solve for the map width subtending the labelled ellipsoidal distance at centre."""
    geo=crs.geodetic_crs
    tr=Transformer.from_crs(crs,geo,always_xy=True)
    geod=geo.get_geod()
    def length(fraction,cy=y):
        dx=width*fraction/2
        a,b=tr.transform(x-dx,cy)
        c,d=tr.transform(x+dx,cy)
        return abs(geod.inv(a,b,c,d)[2])
    limit=length(.22)
    if not math.isfinite(limit) or limit<=0: raise ValueError('无法核算中心比例尺，请检查投影及范围')
    base=10**math.floor(math.log10(limit/2))
    _,step,n=max((m*base*k,m*base,k) for m in (1,2,5) for k in (2,3) if m*base*k<=limit)
    lo,hi=0.,.22
    for _ in range(52):
        mid=(lo+hi)/2
        if length(mid)<n*step: lo=mid
        else: hi=mid
    measured=length(hi)
    if not math.isclose(measured,n*step,rel_tol=1e-6,abs_tol=1e-6):
        raise ValueError('中心比例尺无法稳定求解，请调整投影')
    return dict(step_m=step,segments=n,fraction=hi,measured_m=measured)

def surround(fig,ax,crs,ypos,r):
    from matplotlib.lines import Line2D
    fig.canvas.draw()
    x0,x1=ax.get_xlim(); y0,y1=ax.get_ylim()
    sc=center_scale(crs,(x0+x1)/2,(y0+y1)/2,x1-x0)
    step,n=sc['step_m'],sc['segments']
    per=ax.get_position().width*sc['fraction']/n
    left=.05
    div,unit=(1000,'km') if step>=1000 else (1,'m')
    color='#123648'
    sc.update(ticks=[i*step/div for i in range(n+1)],unit=unit,
              label='格网北' if crs.is_projected else '北',frame_fraction=ax.get_position().width)
    r['scale']=sc
    def line(xx,yy,lw):
        fig.add_artist(Line2D(xx,yy,transform=fig.transFigure,color=color,lw=lw,solid_capstyle='butt'))
    line([left,left+n*per],[ypos,ypos],1.2)
    spacing=per*fig.get_figwidth()*72
    for i,val in enumerate(sc['ticks']):
        xp=left+i*per
        line([xp,xp],[ypos-.002,ypos+.006],1.)
        if i not in (0,n) and spacing<max(7.5,r.get('font_floor_pt',0))*max(1.5,len(f'{val:g}')*.8):
            sc.setdefault('hidden_interior_ticks',[]).append(i)
            continue
        fig.text(xp,ypos+.008,f'{val:g}',ha='center',va='bottom',size=7.5,color=color)
    fig.text(left+n*per+.018,ypos,unit+'  ·  图心',size=8,color=color,va='center')
    fig.text(.34,ypos,'↑ '+sc['label'],size=9,weight='bold',color=color,va='center')
    if len(crs.axis_info)<2 or (crs.is_projected and {a.direction for a in crs.axis_info[:2]}!={'east','north'}):
        raise ValueError('坐标轴方向特殊，请先转成常规东、北坐标系后绘制方向符号')

def inspect_layout(fig,r,colors):
    """Read actual renderer extents, including formatted colorbar tick labels."""
    from matplotlib.text import Text
    from matplotlib.transforms import Bbox
    if r.get('font_floor_pt'):
        for txt in fig.findobj(Text):
            if txt.get_fontsize()<r['font_floor_pt']: txt.set_fontsize(r['font_floor_pt'])
    fig.canvas.draw()
    renderer=fig.canvas.get_renderer()
    labels=[]; conflicts=[]; clipped=[]; tiny=[]
    for txt in fig.findobj(Text):
        if not txt.get_visible() or not txt.get_text().strip(): continue
        if txt.axes is not None and not txt.axes.get_visible(): continue
        box=txt.get_window_extent(renderer)
        if box.width<1 or box.height<1: continue
        name=txt.get_text()[:46]
        if not fig.bbox.contains(*box.min) or not fig.bbox.contains(*box.max):
            clipped.append(name)
        if txt.get_fontsize()<6: tiny.append(name)
        for other,b,_ in labels:
            inter=Bbox.intersection(b,box)
            if inter and inter.width>1 and inter.height>1: conflicts.append([other,name])
        labels.append((name,box,txt.get_fontsize()))
    r['layout']=dict(text_count=len(labels),min_pt=min(z[2] for z in labels),
        overlaps=conflicts[:30],outside=clipped[:30],small=tiny[:30],colors=list(dict.fromkeys(colors))[:16],
        width_in=float(fig.get_figwidth()),height_in=float(fig.get_figheight()))
    if clipped or conflicts or tiny:
        r['review'].append(f'图面文字复核，疑似重叠 {len(conflicts)} 对、越页 {len(clipped)} 处、小于 6 pt {len(tiny)} 处，详见 layout')

def proof(a,r):
    folder=a.out
    with Image.open(folder/'map.png') as src:
        src.load()
        layout=r.get('layout',{})
        width=layout.get('width_in',src.width/a.dpi)
        if layout:
            if abs(src.width-width*a.dpi)>1 or abs(src.height-layout['height_in']*a.dpi)>1 or any(abs(v-a.dpi)>.2 for v in src.info.get('dpi',(0,0))):
                raise ValueError('PNG 的实际尺寸、分辨率与版面不符')
        src.thumbnail((1300,1250))
        preview=src.convert('RGB')
        lo,hi=preview.convert('L').getextrema()
        if hi-lo<10: raise ValueError('地图为空或对比度异常')
    with (folder/'map.pdf').open('rb') as pdf:
        if pdf.read(5)!=b'%PDF-': raise ValueError('PDF 文件头无效')
        pdf.seek(-32,2)
        if b'%%EOF' not in pdf.read(): raise ValueError('PDF 不完整')
    ratio=(a.print_width_mm or width*25.4)/(width*25.4)
    # CartoBridge proofing is advisory. For an enlarged page report actual effective DPI.
    check=evaluate(layout.get('colors',[]),1.,layout.get('min_pt',0)*ratio)
    check.update(scale=ratio,print_width_mm=width*25.4*ratio,effective_dpi=a.dpi/ratio)
    if not layout: r['review'].append('原生布局需另查实际图框、字体和比例尺')
    if check['smallest_pt'] is not None and check['smallest_pt']<6:
        r['review'].append('指定印刷宽度下最小字号不足 6 pt，请调整排版')
    if a.print_width_mm and check['effective_dpi']<299.9: r['review'].append('指定宽度下 PNG 有效分辨率低于 300 DPI')
    if check['modes']['original']['similar_pairs']: r['review'].append('原色图例存在相近色，请复核区分度')
    dest=folder/'proof'
    dest.mkdir()
    for mode in MATRICES: preview.filter(lut(mode)).save(dest/(mode+'.png'))
    r['print_proof']=check
    write(dest/'proof.json',check)

def seal(folder):
    files={p.relative_to(folder).as_posix():sha(p) for p in sorted(folder.rglob('*'))
           if p.is_file() and not p.is_symlink() and not p.name.startswith('.') and p!=folder/'manifest.json'}
    write(folder/'manifest.json',files)

def verify(folder):
    import json
    folder=Path(folder).resolve()
    items=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
    required={'report.json','report.md','map.png','map.pdf','preview.png','proof/proof.json'}
    if not required.issubset(items): raise ValueError('清单缺少必备文件')
    failures=[]
    for rel,digest in items.items():
        p=folder/rel
        if not p.resolve().is_relative_to(folder) or p.is_symlink() or not p.is_file() or sha(p)!=digest:
            failures.append(rel)
    if failures: raise ValueError('文件已变化或缺失 '+', '.join(failures))
    return len(items)

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--verify',required=True)
    try: print('清单内文件一致',verify(parser.parse_args().verify),'项。仅核对文件完整性。')
    except Exception as exc: parser.exit(1,str(exc)+'\n')
