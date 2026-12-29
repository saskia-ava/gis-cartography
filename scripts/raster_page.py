"""Render single maps and linked small multiples. Preserve numeric rasters separately."""
from pathlib import Path
import math
import numpy as np
from draw import configure,plt,mc,pe,Line2D,Rectangle,ink,muted,paper
from matplotlib.ticker import FuncFormatter,MaxNLocator
from PIL import Image
from pyproj import Transformer
from engines import select

def palette(a,r,maps):
    rgb=maps[0][1].shape[0]==3
    def extent(values):
        return float(np.nanmin(values)),float(np.nanmax(values))
    if rgb:
        ranges=[]
        for i in range(3):
            v=np.concatenate([x[i].ravel()[::max(1,x[i].size//150000)] for _,x,_ in maps])
            v=v[np.isfinite(v)]
            if not len(v): v=np.concatenate([x[i][np.isfinite(x[i])] for _,x,_ in maps])
            lo,hi=np.percentile(v,[2,98])
            if lo==hi: lo,hi=extent(v)
            if lo==hi: lo,hi=0.,max(255.,float(hi))
            ranges.append([float(lo),float(hi)])
        r['rgb_range']=ranges
        return None,None
    name=a.palette or {'hillshade':'gray','aspect':'twilight','slope':'magma'}.get(a.terrain,'lagoon')
    r['palette']=name
    colors={'lagoon':['#f5e9b5','#badfbc','#69c8b5','#219e9f','#176d87','#123450'],
            'terrain':['#184f4c','#337868','#6e9f78','#b3c793','#e4d6a2','#cf9c6c','#aa6a4e','#845048','#dfcbc1','#fffaf0']}
    cmap=mc.LinearSegmentedColormap.from_list(name,colors[name]) if name in colors else plt.get_cmap(name)
    low=min(extent(b)[0] for _,b,_ in maps)
    high=max(extent(b)[1] for _,b,_ in maps)
    r['classification']=a.classify
    if a.classify=='continuous':
        if low==high:
            r['review'].append('所有有效像元数值相同')
            low-=.5; high+=.5
        if a.terrain=='aspect': low,high=0.,360.
        r['breaks']=[low,high]
        return cmap,mc.Normalize(low,high)
    if a.classify=='custom':
        cuts=np.array([float(t) for t in a.breaks.split(',')])
        if (not 2<=len(cuts)<=13 or not np.isfinite(cuts).all() or not np.all(np.diff(cuts)>0)
                or cuts[0]>low or cuts[-1]<high): raise ValueError('分级界点须递增且覆盖全部有效值，最多 12 级')
    elif a.classify=='equal': cuts=np.linspace(low,high,a.classes+1)
    else:
        vec=np.concatenate([v[np.isfinite(v)] for _,v,_ in maps])
        if a.classify=='jenks':
            from jenkspy import jenks_breaks
            if len(vec)>6000:
                vec=np.quantile(vec,np.linspace(0,1,6000))
                r['jenks_quantile_sample']=6000
            cuts=np.array(jenks_breaks(vec,n_classes=a.classes))
            # Jenks upper limits are inclusive. Move interior boundaries to the next float.
            cuts[1:-1]=np.nextafter(cuts[1:-1],np.inf)
        else:
            cuts=np.quantile(vec,np.linspace(0,1,a.classes+1))
    if np.any(np.diff(cuts)<=0): raise ValueError('分级界点重复，请减少级数或更换分级方式')
    r['breaks']=cuts.tolist()
    return cmap,mc.BoundaryNorm(cuts,cmap.N,clip=True)

def pixels(arr,r,cmap,norm):
    if cmap is not None: return cmap(norm(np.ma.masked_invalid(arr[0])),bytes=True)
    rgba=np.zeros((arr.shape[1],arr.shape[2],4),np.uint8)
    for k,(lo,hi) in enumerate(r['rgb_range']):
        rgba[:,:,k]=np.nan_to_num(255*np.clip((arr[k]-lo)/(hi-lo),0,1)).astype('uint8')
    rgba[:,:,3]=255*np.isfinite(arr[0])
    return rgba

def plot(a,r,maps,t,crs,zones,overlay,cmap,norm):
    configure()
    count=len(maps)
    cols=1 if count==1 else (2 if count in (2,4) else 3)
    rows=math.ceil(count/cols)
    fig=plt.figure(figsize=(13,8.5 if rows==1 else 4.4*rows+2.5),facecolor=paper)
    def label(x,y,s,sz=10,c=ink,bold=False,**kw):
        fig.text(x,y,str(s),fontsize=sz,va='center',color=c,weight='bold' if bold else 'normal',**kw)
    def rule(x,y,end,color='#b5c7c4'):
        fig.add_artist(Line2D([x,end],[y,y],lw=.8,color=color,transform=fig.transFigure))
    def clip(s,n):
        if len(s)<=n: return s
        if s not in r.setdefault('shortened',[]):
            r['shortened'].append(s)
            if len(r['shortened'])==1: r['review'].append('图面有文字缩写，核对 shortened 原文及单位')
        return s[:n-1]+'…'
    rgb=cmap is None
    station=maps[0][2] is not None
    has_values=station and 'value' in maps[0][2]
    title=a.title or ('多期栅格对比' if count>1 else maps[0][0])
    label(.048,.95,'G I S    /    R A S T E R     '+('S E R I E S' if count>1 else 'A T L A S'),9,'#167064',True)
    label(.952,.95,clip(crs.to_string(),48),9,muted,ha='right')
    label(.048,.882,title,min(25,530/max(1,len(title))),ink,True)
    label(.952,.872,f"{count:02d}  期" if count>1 else f"{maps[0][1].shape[2]:,} × {maps[0][1].shape[1]:,}  像元",11,muted,ha='right')
    rule(.048,.829,.952,ink)
    h,w=maps[0][1].shape[1:]
    x0,y1=t*(0,0); x1,y0=t*(w,h)
    aspect=1/max(.01,math.cos(math.radians((y0+y1)/2))) if crs.is_geographic else 1.
    if has_values:
        values=np.concatenate([point.value.values for _,_,point in maps])
        vmin,vmax=values.min(),values.max()
    def radius(v): return 42+122*(v-vmin)/(vmax-vmin) if has_values and vmax>vmin else 76
    side=count==1
    if side:
        label(.748,.773,clip(a.legend or a.value or '监测点',17) if station else '栅格摘要',12,ink,True)
        rule(.748,.742,.952)
        if station:
            points=maps[0][2]
            listed=points.sort_values('value',ascending=False) if has_values else points
            for j,(_,row) in enumerate(listed.head(11).iterrows()):
                y=.706-j*.043
                fig.add_artist(Line2D([.757],[y],marker='o',ms=math.sqrt(radius(row.value) if has_values else 66),
                                       color='#df552e',mec=paper,transform=fig.transFigure))
                label(.775,y,clip(row.label,11),9)
                if has_values: label(.952,y,f'{row.value:,.4g}',9,ink,True,ha='right')
            label(.748,.206,('列出前 11 个点位  ·  ' if len(points)>11 else '')+f'有效点位 {len(points)} 个',8.5,muted)
            if has_values: label(.748,.17,'圆点随表格数值增大' if vmax>vmin else '表格指标值相同',8.5,muted)
        else:
            arr=maps[0][1]
            stats=[('有效像元',f"{r['outputs'][0]['valid']:,}"),('波段数',len(arr))]
            if not rgb: stats.extend([('最大值',f'{np.nanmax(arr):,.5g}'),('均值',f'{np.nanmean(arr):,.5g}'),('最小值',f'{np.nanmin(arr):,.5g}')])
            if zones is not None: stats.append(('统计分区',len(zones)))
            for j,(k,v) in enumerate(stats):
                label(.748,.695-j*.076,k,10,muted)
                label(.952,.695-j*.076,v,12,ink,True,ha='right')
    elif station:
        desc=clip(a.legend or a.value or '站点',18)
        label(.948,.8,'●  '+desc+('  /  点越大数值越高' if has_values and vmax>vmin else ''),8,'#bb4323',ha='right')
    mask_style=dict(facecolor='#eef2ef',edgecolor='#8ea1a3',hatch='//////',linewidth=.35)
    plt.rcParams['hatch.linewidth']=.5
    r['masked_pattern']=any(z['masked']>0 for z in r['outputs'])
    for i,(period,arr,pts) in enumerate(maps):
        cw=(.65 if side else .887)/cols
        rh=.536/rows
        left=.063+(i%cols)*cw
        bottom=.23+(rows-1-i//cols)*rh
        ax=fig.add_axes([left,bottom,cw-(.019 if side else .038),rh-(.01 if side else .06)])
        if r['outputs'][i]['masked']:
            ax.add_patch(Rectangle((0,0),1,1,transform=ax.transAxes,zorder=-1,**mask_style))
        ax.imshow(pixels(arr,r,cmap,norm),extent=(x0,x1,y0,y1),origin='upper',interpolation='nearest',aspect=aspect)
        for layer,stroke in ((zones,.58),(overlay,1.2)):
            if layer is not None:
                layer.boundary.plot(ax=ax,color=ink,linewidth=stroke,aspect=None,alpha=.8)
        if zones is not None and 'value' in zones and len(zones)<=30:
            for _,row in zones.iterrows():
                pt=row.geometry.representative_point()
                ax.text(pt.x,pt.y,f'{row.value:.4g}',ha='center',va='center',size=8,clip_on=True,
                        color=ink,path_effects=[pe.withStroke(linewidth=2,foreground=paper)])
        ax.set(xlim=(x0,x1),ylim=(y0,y1),xlabel='',ylabel='')
        ax.set_aspect(aspect)
        if pts is not None:
            ax.scatter(pts.geometry.x,pts.geometry.y,s=radius(pts.value) if has_values else 66,
                       color='#df552e',edgecolors='white',linewidths=1.3,zorder=5)
            fig.canvas.draw()
            screen=ax.transData.transform(np.column_stack([pts.geometry.x,pts.geometry.y]))
            sizes=np.asarray(radius(pts.value) if has_values else 66)
            sizes=np.broadcast_to(sizes,len(pts))
            radii=(np.sqrt(sizes)+1.3)*fig.dpi/144
            max_radius=radii.max()
            from shapely import points as make_points, STRtree
            symbols=make_points(screen)
            tree=STRtree(symbols)
            collisions=0
            for idx,pt in enumerate(symbols):
                candidates=tree.query(pt,predicate='dwithin',distance=radii[idx]+max_radius)
                near=candidates[candidates<idx]
                if len(near):
                    distances=np.linalg.norm(screen[near]-screen[idx],axis=1)
                    collisions+=int((distances<radii[near]+radii[idx]).sum())
                if collisions>=10000: break
            edges=int(((screen-radii[:,None]<ax.bbox.min)|(screen+radii[:,None]>ax.bbox.max)).any(axis=1).sum())
            r.setdefault('symbols',[]).append(dict(period=period,overlaps=collisions,edge=edges))
            if collisions or edges:
                r['review'].append(f'{period} 圆点疑似重叠 {collisions} 对（达到一万对后停止计数），触及图框 {edges} 个。未移动点位')
            if side and len(pts)<=15:
                from matplotlib.transforms import Bbox
                labels=[Bbox.from_extents(x-s,y-s,x+s,y+s) for (x,y),s in zip(screen,radii)]
                for _,row in pts.iterrows():
                    for dx,dy,ha in [(10,7,'left'),(-10,7,'right'),(10,-11,'left'),(-10,-11,'right')]:
                        txt=ax.annotate(clip(row.label,10),(row.geometry.x,row.geometry.y),xytext=(dx,dy),
                            textcoords='offset points',size=max(8.5,r.get('font_floor_pt',0)),color=ink,weight='bold',ha=ha,zorder=6,
                            path_effects=[pe.withStroke(linewidth=2.6,foreground=paper)])
                        bounds=txt.get_window_extent(fig.canvas.get_renderer()).expanded(1.05,1.25)
                        if ax.bbox.contains(*bounds.min) and ax.bbox.contains(*bounds.max) and not any(bounds.overlaps(b) for b in labels):
                            labels.append(bounds)
                            break
                        txt.remove()
                    else:
                        r.setdefault('suppressed_labels',[]).append(row.label)
        if not side: ax.set_title(clip(period,25),fontsize=10,color=ink,weight='bold',pad=5)
        for spine in ax.spines.values(): spine.set_color('#adc4c1')
        ax.tick_params(axis='both',colors=muted,labelsize=7,length=2.5,pad=4)
        if count>1: ax.set_xticks([]); ax.set_yticks([])
        else:
            for axis,span in ((ax.xaxis,x1-x0),(ax.yaxis,y1-y0)):
                axis.set_major_locator(MaxNLocator(5,prune='both'))
                dp=max(0,min(7,math.ceil(-math.log10(span/6))))
                axis.set_major_formatter(FuncFormatter(lambda v,_,dp=dp: f'{v:.{dp}f}'+('°' if crs.is_geographic else '')))
            ax.tick_params(axis='y',labelrotation=90)
        if i==0: first=ax
    from standards import surround,inspect_layout
    surround(fig,first,crs,.161,r)
    legend=a.raster_legend or (a.legend or a.value if a.join=='pixels' else None) or {
        'hillshade':'山体阴影','slope':'坡度（°）','aspect':'坡向（°）'}.get(a.terrain,'栅格值')
    if zones is not None:
        label(.59,.163,'─  分区界线',8,ink)
    if overlay is not None: label(.465,.163,'━  裁剪范围',8,ink)
    if a.join=='zones' and len(zones)>30:
        r['review'].append('分区数超过 30，区内表格指标仅列在统计表内')
    if a.join=='zones' and len(zones)<=30:
        label(.748,.155,clip('区内标注 · '+(a.legend or a.value),20),9,ink)
    label(.048,.122,'RGB  /  2–98%' if rgb else clip(legend,18),9,ink,True)
    if not rgb and a.classify!='continuous' and a.join!='zones':
        method={'jenks':'自然断点','quantile':'分位数','equal':'等距','custom':'自定义'}[a.classify]
        label(.75,.163,f'{method}  ·  {len(r["breaks"])-1} 级'+('  ·  分位抽样' if 'jenks_quantile_sample' in r else ''),8,muted)
    if not rgb:
        cbax=fig.add_axes([.235,.116,.465 if side else .704,.016])
        cuts=r['breaks']
        cb=fig.colorbar(plt.cm.ScalarMappable(norm,cmap),cax=cbax,orientation='horizontal',
                        ticks=cuts if len(cuts)>2 else np.linspace(*cuts,5))
        if a.classify!='continuous':
            for precision in range(5,16):
                legend_ticks=[f'{v:.{precision}g}' for v in cuts]
                if len(set(legend_ticks))==len(cuts): break
            else:
                r['review'].append('分级界点显示精度不足，请改用较少分级')
            cb.ax.set_xticklabels(legend_ticks)
        cb.outline.set_visible(False)
        cb.ax.tick_params(labelsize=7.5,length=2,colors=muted)
    rule(.048,.069,.952)
    if r.get('suppressed_labels'): r['review'].append('部分点名因遮挡未标注，请查 suppressed_labels')
    source='栅格 · '+(r.get('raster_issuer') or r['grids'][0]['file'])
    if r.get('raster_version'): source+='  '+r['raster_version']
    if 'table' in r: source+='   /   表格 · '+r['table']['file']+('  '+r['table']['year'] if r['table'].get('year') else '')
    if zones is not None:
        label(.048,.021,'分区 · '+clip(r['source']['issuer']+'  '+r['source']['version'],56),8,muted)
    label(.048,.046,clip(source,58),8.5,muted)
    if r['masked_pattern']:
        fig.add_artist(Rectangle((.795,.025),.029,.02,transform=fig.transFigure,**mask_style))
        label(.835,.035,'无数据或掩膜',8.5,muted)
    if r['review']: label(.947,.035,'待核',8.5,muted,ha='right')
    inspect_layout(fig,r,r.get('chips',[]))
    for ext in ('pdf','png'):
        fig.savefig(a.out/('map.'+ext),dpi=a.dpi,facecolor=paper)
    plt.close(fig)
    with Image.open(a.out/'map.png') as im:
        im.thumbnail((1300,1250))
        im.save(a.out/'preview.png')

def render(a,r,maps,t,crs,zones,overlay):
    cfg=select(a.engine,a.template)
    r['engine']=cfg
    if not cfg['selected']: raise RuntimeError(cfg['reason'])
    cmap,norm=palette(a,r,maps)
    if cmap is not None:
        if a.classify=='continuous':
            r['chips']=[mc.to_hex(cmap(v)) for v in np.linspace(0.,1.,5)]
        else:
            edges=np.array(r['breaks'])
            r['chips']=[mc.to_hex(cmap(norm(v))) for v in edges[:-1]]
            r['class_counts']=[]
            for period,arr,_ in maps:
                data=arr[0][np.isfinite(arr[0])]
                counts=np.histogram(data,bins=edges)[0]
                if sum(counts)!=len(data): raise ValueError('图例未覆盖全部有效像元')
                if not np.allclose([mc.to_rgba(col) for col in r['chips']],cmap(norm(edges[:-1])),atol=.002):
                    raise ValueError('分级颜色与图例渲染不一致')
                for j,n in enumerate(counts):
                    r['class_counts'].append(dict(时期=period,级别=j+1,下界=float(edges[j]),上界=float(edges[j+1]),
                        区间='左闭右闭' if j==len(counts)-1 else '左闭右开',像元数=int(n),色值=r['chips'][j]))
    if cfg['selected']=='arcpy':
        from raster_pro import project
        project(a,r,maps,t,crs,zones,overlay,cmap,norm)
    plot(a,r,maps,t,crs,zones,overlay,cmap,norm)
