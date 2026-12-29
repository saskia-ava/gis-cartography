"""Keep untouched geometries. Measure disagreement in a common local equal-area CRS."""
import geopandas as gpd
import pandas as pd
import shapely as sh
import numpy as np
from pyproj import Transformer
from pyproj.crs import ProjectedCRS
from pyproj.crs.coordinate_operation import LambertAzimuthalEqualAreaConversion

def check(d):
    if not len(d) or d.crs is None:
        raise ValueError('空数据或坐标参考系未知。请核对原始元数据')
    bad=d.geometry.isna() | d.is_empty | ~d.is_valid | ~d.geom_type.isin(['Polygon','MultiPolygon'])
    if bad.any():
        raise ValueError(f'非面、空或无效几何，记录 {list(d.index[bad])[:20]}，未自动修补')
    if not np.isfinite(d.total_bounds).all():
        raise ValueError('坐标超出变换范围')
    if d.crs.is_geographic:
        w,s,e,n=d.total_bounds
        if w < -180 or e > 180 or s < -90 or n > 90:
            raise ValueError('经纬度超界，核对坐标与轴顺序')

def normalize(d,code,name=None):
    check(d)
    if code not in d or (name and name not in d):
        raise ValueError('检查区划代码或名称列。现有字段 '+str(list(d.columns)))
    key=d[code].astype('string').str.strip()
    if key.isna().any() or (key=='').any() or key.duplicated().any():
        raise ValueError('区划代码须唯一且非空。请核对重复行和前导零')
    labels=d[name].astype('string').str.strip() if name else key
    if labels.isna().any() or (labels=='').any():
        raise ValueError('名称为空')
    return gpd.GeoDataFrame(dict(code=key,label=labels),geometry=d.geometry,crs=d.crs).set_index('code').sort_index()

def transform(d,crs):
    if d.crs.equals(crs): return d.copy()
    tr=Transformer.from_crs(d.crs,crs,always_xy=True,allow_ballpark=False,only_best=True)
    geom=sh.transform(d.geometry.array,tr.transform,interleaved=False)
    if not np.isfinite(sh.get_coordinates(geom)).all():
        raise ValueError('坐标变换失败，核对基准面、坐标范围或所需格网。未采用近似变换')
    result=gpd.GeoDataFrame(d.drop(columns='geometry'),geometry=geom,crs=crs)
    check(result)
    return result

def metric(d):
    native=d.crs.geodetic_crs
    if not native or native.axis_info[0].unit_name!="degree":
        raise ValueError("仅支持以度为单位的地理基准")
    w,s,e,n=transform(d,native).total_bounds
    if e-w>160 or n-s>120:
        raise ValueError('范围过大或跨日期变更线，请分区制图和核验')
    return ProjectedCRS(name='Local LAEA',geodetic_crs=native,
        conversion=LambertAzimuthalEqualAreaConversion(round((n+s)/2,8),round((w+e)/2,8)))

def count(g):
    parts=sh.get_parts(g)
    return len(parts),sum(len(p.interiors) for p in parts)

def topology(d):
    union=d.geometry.union_all()
    pairs=d.sindex.query(d.geometry,predicate='intersects')
    a,b=pairs[:,pairs[0]<pairs[1]]
    overlaps=sh.intersection(d.geometry.array[a],d.geometry.array[b])
    conflicts=[(str(d.index[i]),str(d.index[j]),g) for i,j,g in zip(a,b,overlaps) if g.area>0]
    holes=[sh.Polygon(ring) for p in sh.get_parts(union) for ring in p.interiors]
    return union,dict(overlap_pairs=len(conflicts),pair_overlap_m2=sum(o.area for _,_,o in conflicts),
                      interior_voids=len(holes),void_m2=sum(g.area for g in holes)),conflicts,holes

def compare(ref,test,out,area_tol,dist_tol,compare_names,report,mask=None):
    rows=[]; diff=[]; ok=True
    def add(kind,code,g):
        if not g.is_empty and g.area>0:
            diff.append(dict(issue=kind,code=code,area_m2=g.area,geometry=g))
    for k in ref.index.union(test.index):
        row={'code':k}
        if k not in ref.index or k not in test.index:
            status='missing' if k not in test.index else 'extra'
            geo=(ref if status=='missing' else test).geometry[k]
            row.update(result=status,delta_m2=geo.area)
            add(status,k,geo)
            ok=False
        else:
            r,t=ref.geometry[k],test.geometry[k]
            same=r.equals(t)
            delta=0. if same else r.symmetric_difference(t).area
            dist=0. if same else float(sh.hausdorff_distance(r.boundary,t.boundary,densify=0.25))
            rp,rh=count(r); tp,th=count(t)
            good=delta<=area_tol and dist<=dist_tol and rp==tp and rh==th
            if compare_names and ref.label[k]!=test.label[k]: good=False
            row.update(name=ref.label[k],candidate_name=test.label[k],ref_m2=r.area,actual_m2=t.area,
                       delta_m2=delta,delta_pct=100*delta/r.area,hausdorff_m=dist,
                       ref_parts=rp,actual_parts=tp,ref_holes=rh,actual_holes=th,result='ok' if good else 'changed')
            if not same:
                add('removed',k,r.difference(t))
                add('added',k,t.difference(r))
            ok &= good
        rows.append(row)
    pd.DataFrame(rows).to_csv(out/'districts.csv',index=False,encoding='utf-8-sig')
    report['code_failures']=[r['code'] for r in rows if r['result']!='ok']
    report['max_district_delta_m2']=max(r['delta_m2'] for r in rows)
    report['max_discrete_hausdorff_m']=max((r.get('hausdorff_m',0) for r in rows),default=0)
    baseline,rt,rconf,rholes=topology(ref)
    actual,at,conf,holes=topology(test)
    report.update(reference_topology=rt,output_topology=at)
    old={(i,j):geo for i,j,geo in rconf}
    fallback=sh.Polygon()
    for i,j,g in conf:
        add('overlap',i+'/'+j,g)
        if g.difference(old.get((i,j),fallback)).area>area_tol: ok=False
    for g in holes: add('void_review','',g)
    expected=mask if mask is not None else baseline
    gap=expected.difference(actual); excess=actual.difference(expected)
    add('gap','',gap); add('excess','',excess)
    report.update(coverage_basis='explicit mask' if mask is not None else 'reference union',
                  gap_m2=gap.area,excess_m2=excess.area)
    if max(gap.area,excess.area)>area_tol: ok=False
    if diff:
        gpd.GeoDataFrame(diff,crs=ref.crs).to_file(out/'issues.gpkg',layer='issues',driver='GPKG')
    if rt['overlap_pairs'] or rt['interior_voids'] or at['overlap_pairs'] or at['interior_voids']:
        report['review'].append('发现重叠或内环，核对原始精度、水域、飞地和合法留空。未自动消除。')
    return ok
