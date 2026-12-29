"""Vector map page. Place labels inside polygons only, no geographic generalization."""
import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt, font_manager as fm, colors as mc, patheffects as pe
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle, Polygon
from pathlib import Path
import numpy as np
import math, os
from PIL import Image
from shapely import maximum_inscribed_circle

ink='#123648'
sea='#eaf2f1'
paper='#fbfaf6'
muted='#446673'
from styling import district_colors
def configure():
    for filename in (os.environ.get('GIS_FONT',''),'/System/Library/Fonts/Hiragino Sans GB.ttc',
                     'C:/Windows/Fonts/msyh.ttc','/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'):
        if filename and Path(filename).is_file():
            fm.fontManager.addfont(filename)
            font=fm.FontProperties(fname=filename).get_name()
            break
    else:
        raise ValueError('请设置 GIS_FONT 为可读的中文字体文件，如 Noto Sans CJK')
    import logging
    logging.getLogger('matplotlib.font_manager').setLevel(logging.ERROR)
    matplotlib.rcParams.update({'font.family':['DejaVu Sans',font],'axes.unicode_minus':False,
        'text.parse_math':False,'pdf.fonttype':42,'path.simplify':False,'agg.path.chunksize':0})

def page(d,out,title,credit,version,metric,review,mode,dpi=300,report=None):
    configure()
    if report is None: report={}
    fig=plt.figure(figsize=(13,8.6),facecolor=paper)
    def text(x,y,s,size=10,c=ink,weight='normal',**kwargs):
        obj=fig.text(x,y,str(s),fontsize=size,color=c,weight=weight,va='center',**kwargs)
        return obj
    def rule(x,y,x2,y2,c='#c8d7d3',w=.8):
        fig.add_artist(Line2D([x,x2],[y,y2],transform=fig.transFigure,color=c,lw=w))
    text(.045,.946,'G I S    /    B O U N D A R I E S',10,'#00796e','bold')
    text(.955,.946,version,10,muted,ha='right')
    text(.045,.88,title,min(26,640/max(1,len(title))),ink,'bold')
    text(.955,.875,f'{len(d):02d}  区域',13,muted,ha='right')
    rule(.045,.823,.955,.823,ink,1.1)
    side=len(d)<=20 and max(map(len,d.label))<=13 and max(map(len,d.index))<=5
    if side and metric:
        side=all(len(str(k))<=4 and len(r.label)<=8 for k,r in d.iterrows())
    rect=[.045,.138,.67 if side else .91,.645]
    ax=fig.add_axes(rect)
    ax.set_facecolor(sea)
    ax.set_xticks([]); ax.set_yticks([])
    for spine in ax.spines.values(): spine.set_visible(False)
    x0,y0,x1,y1=d.total_bounds
    width=max((x1-x0)*1.09,(y1-y0)*1.1*rect[2]*13/(rect[3]*8.6))
    height=width*rect[3]*8.6/(rect[2]*13)
    x=(x0+x1)/2; y=(y0+y1)/2
    ax.set(xlim=(x-width/2,x+width/2),ylim=(y-height/2,y+height/2))
    if metric:
        v=d['value']
        lo,hi=float(v.min()),float(v.max())
        if hi==lo: raise ValueError('所有专题值相同，无法绘制分级色带')
        cmap=mc.LinearSegmentedColormap.from_list('lagoon',['#e1efe0','#8ed4bf','#38acaa','#10758a','#103754'])
        norm=mc.Normalize(lo,hi)
        fills=[cmap(norm(z)) for z in v]
    else:
        assigned=district_colors(d)
        fills=list(assigned.values())
    d.plot(ax=ax,color=fills,edgecolor=paper,linewidth=.85,aspect=1)
    d.boundary.plot(ax=ax,color=ink,linewidth=.36,aspect=1)
    ax.set_xlabel(""); ax.set_ylabel("")
    if side:
        text(.747,.762,'区域索引' if not metric else metric,12,ink,'bold')
        for i,(k,r) in enumerate(d.iterrows()):
            yy=.725-i*(.56/max(17,len(d)-1))
            fig.add_artist(Rectangle((.747,yy-.009),.012,.018,color=fills[i],transform=fig.transFigure))
            text(.771,yy,k,9,muted,'bold')
            text(.81,yy,r.label,9.5)
            if metric: text(.955,yy,f'{r.value:,.4g}',8.5,ink,ha='right')
            radius=maximum_inscribed_circle(r.geometry,tolerance=width/4000)
            if radius.length/width*rect[2]*13*72 < max(6.,2.9*len(k)+1):
                report.setdefault('suppressed_codes',[]).append(k)
                continue
            p=radius.coords[0]
            ax.text(*p,k,color=ink,fontsize=8.4,weight='bold',ha='center',va='center',
                    path_effects=[pe.withStroke(linewidth=2.4,foreground=paper)])
    elif len(d)<=200:
        # Centre compact codes on the largest inscribed circle; suppress cramped labels.
        for k,g in d.geometry.items():
            if len(k)>8: continue
            radius=maximum_inscribed_circle(g,tolerance=width/2400)
            if radius.length/width*rect[2]*13*72 < 2.35*len(k)+1: continue
            px,py=radius.coords[0]
            ax.text(px,py,k,color=ink,fontsize=7.2,weight='bold',ha='center',va='center',
                    path_effects=[pe.withStroke(linewidth=2.0,foreground=paper)])
    if metric:
        bar=fig.add_axes([.748,.114,.205,.009] if side else [.59,.114,.365,.009])
        cb=fig.colorbar(plt.cm.ScalarMappable(norm,cmap),cax=bar,orientation='horizontal',ticks=[lo,hi])
        cb.ax.tick_params(labelsize=7,length=2,pad=1)
        cb.outline.set_visible(False)
        if not side: text(.43,.119,metric,8)
    from standards import surround,inspect_layout
    surround(fig,ax,d.crs,.103,report)
    rule(.045,.084,.955,.084)
    if metric and 'table' in report:
        text(.045,.062,credit,9,ink)
        text(.045,.034,'表格 · '+report['table']['file']+'  '+report['table'].get('year',''),8,muted)
    else: text(.045,.052,credit,9,ink)
    text(.955,.052,('需复核  /  ' if review else '')+mode+'    ·    LAEA',8.5,muted,ha='right')
    inspect_layout(fig,report,[mc.to_hex(c) for c in fills] if not metric else [mc.to_hex(cmap(z)) for z in np.linspace(0.,1.,5)])
    for ext in ('pdf','png'):
        fig.savefig(out/f'map.{ext}',dpi=dpi,facecolor=paper)
    plt.close(fig)
    with Image.open(out/'map.png') as img:
        img.thumbnail((1300,860))
        img.save(out/'preview.png')
