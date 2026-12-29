from pathlib import Path
from unittest.mock import patch
import sys,tempfile,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio as rio
from rasterio.transform import from_origin
from shapely.geometry import box
from pyproj import Transformer
from PIL import Image
from netCDF4 import Dataset
import gis
from sheets import workbook
from raster_page import pixels,palette
from grid import read_grid
from types import SimpleNamespace as NS

class Raster(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir=Path(d.name)
        self.result=self.dir/'out'
        self.arr=np.arange(16,dtype='float32').reshape(4,4)
        self.arr[0,0]=-999
        self.file=self.save('a.tif',self.arr)
        self.z=self.dir/'zones.gpkg'
        self.xls=self.dir/'table.xlsx'
        gpd.GeoDataFrame(dict(code=['01','02'],label=['西','东']),
            geometry=[box(500000,0,500020,40),box(500020,0,500040,40)],crs=32650).to_file(self.z)
        self.zargs=['--zones',self.z,'--id','code','--name','label']
    def save(self,name,data,crs='EPSG:32650',t=None,driver='GTiff'):
        path=self.dir/name
        data=np.asarray(data,dtype='float32')
        if data.ndim==2: data=data[None]
        with rio.open(path,'w',width=data.shape[2],height=data.shape[1],count=len(data),
            driver=driver,dtype=data.dtype,crs=crs,transform=t or from_origin(500000,40,10,10),nodata=-999) as d:
            d.write(data)
        return path
    def execute(self,*opts,vector=False):
        args=['--engine','python','--out',str(self.result),'--dpi','150']
        if not vector: args+=['--raster',str(self.file)]
        a=gis.parser().parse_args(args+list(map(str,opts)))
        self.result.mkdir()
        r={'review':[]}
        with patch('raster_page.plot'),patch('draw.page'):
            status=gis.build(a,r)
        self.assertEqual(status,0)
        return r
    def test_point_sampling_and_crs(self):
        x,y=Transformer.from_crs(32650,4326,always_xy=True).transform([500005,500015,500035],[35,35,5])
        workbook(self.xls,{'站点':pd.DataFrame({'经度':x,'纬度':y,'监测值':[12,17,9]})})
        r=self.execute('--excel',self.xls)
        self.assertEqual(r['points'][0]['nodata'],1)
        table=pd.read_excel(self.result/'statistics.xlsx',sheet_name='点位取值')
        np.testing.assert_equal(table['栅格取值'].values,np.array([np.nan,1,15]))
        self.assertEqual(r['outputs'][0]['valid'],15)
    def test_outside(self):
        workbook(self.xls,{'表':pd.DataFrame({'X':[500001,4430],'Y':[8,9]})})
        with self.assertRaisesRegex(ValueError,'越界'): self.execute('--excel',self.xls,'--point-crs',32650)
    def test_ambiguous_point_crs(self):
        workbook(self.xls,{'表':pd.DataFrame({'X':[500001],'Y':[8]})})
        with self.assertRaisesRegex(ValueError,'point-crs'): self.execute('--excel',self.xls)
    def test_ambiguous_sheet(self):
        d=pd.DataFrame({'code':['01','02'],'value':[9,7]})
        workbook(self.xls,{'一':d,'二':d})
        with self.assertRaisesRegex(ValueError,'sheet'): self.execute('--excel',self.xls)
    def test_excel_zonal(self):
        workbook(self.xls,{'区':pd.DataFrame({'区划代码':['02','01'],'数值':[10,22]})})
        self.execute(*self.zargs,'--excel',self.xls)
        df=pd.read_excel(self.result/'statistics.xlsx',sheet_name='分区统计')
        self.assertEqual(df.表格指标.tolist(),[22,10])
        self.assertEqual(df.有效像元.tolist(),[7,8])
        self.assertAlmostEqual(df.均值[0],np.mean([1,4,5,8,9,12,13]))
        self.assertEqual(df.均值[1],8.5)
    def test_excel_vector(self):
        workbook(self.xls,{'区':pd.DataFrame({'区划代码':['02','01'],'数值':[10,22]})})
        self.execute(*self.zargs,'--excel',self.xls,vector=True)
        self.assertEqual(gpd.read_file(self.result/'checked.gpkg').value.tolist(),[22,10])
    def test_clip(self):
        p=self.dir/'left.gpkg'
        gpd.read_file(self.z).iloc[:1].to_file(p)
        r=self.execute('--clip',p)
        self.assertEqual(r['grid']['width'],2)
        self.assertEqual(r['outputs'][0]['valid'],7)
    def test_pixel_lookup(self):
        self.file=self.save('ids.tif',[[1,1],[2,2]])
        workbook(self.xls,{'编码':pd.DataFrame({'分类码':[2,1],'得分':[32,56]})})
        self.execute('--excel',self.xls,'--join','pixels')
        with rio.open(self.result/'processed.tif') as f:
            np.testing.assert_equal(f.read(1),np.array([[56,56],[32,32]]))
    def test_alignment_difference(self):
        second=self.save('b.tif',self.arr+3,t=from_origin(500010,40,10,10))
        r=self.execute(second,'--periods','2020,2025','--classify','quantile')
        self.assertTrue(r['grids'][1]['warped'])
        self.assertEqual(r['difference']['description'],'2025 − 2020')
        notes=pd.read_excel(self.result/'statistics.xlsx',sheet_name='处理说明').set_index('项目')
        self.assertEqual(notes.loc['差值方向','说明'],'2025 − 2020')
        self.assertEqual(notes.loc['共同有效像元','说明'],r['difference']['valid'])
        with rio.open(self.result/'difference.tif') as f:
            self.assertEqual(f.read(1)[2,2],2)
            self.assertTrue(np.isnan(f.read(1)[:,0]).all())
    def test_nodata_transparent_all_methods(self):
        v=np.arange(25,dtype=float).reshape(1,5,5)
        v[0,2,3]=np.nan
        for mode in ('quantile','continuous','jenks','equal','custom'):
            a=NS(terrain=None,palette=None,classify=mode,classes=4,breaks='0,8,12,24')
            c,n=palette(a,{},[('abc',v,None)])
            rgba=pixels(v,{},c,n)
            self.assertEqual(rgba[2,3,3],0)
            self.assertEqual(rgba[0,0,3],255)
    def test_aspect_east(self):
        self.file=self.save('slope.tif',np.tile([50,40,30,20],(4,1)))
        self.execute('--terrain','aspect')
        with rio.open(self.result/'processed.tif') as f:
            np.testing.assert_allclose(f.read(),90.)
    def test_slope(self):
        self.file=self.save('slope.tif',np.tile([50,40,30,20],(4,1)))
        self.execute('--terrain','slope')
        with rio.open(self.result/'processed.tif') as f:
            np.testing.assert_allclose(f.read(),45.)
    def test_source_crs_required(self):
        self.file=self.save('bad.tif',self.arr,crs=None)
        with self.assertRaisesRegex(ValueError,'CRS'): self.execute()
    def test_unreferenced_png(self):
        self.file=self.dir/'raw.png'
        Image.fromarray(np.ones((4,4),np.uint8)).save(self.file)
        with self.assertRaisesRegex(ValueError,'地理变换'): self.execute('--source-crs',32650)
    def test_gcps(self):
        self.file=self.dir/'raw.png'
        Image.fromarray(np.ones((4,4),np.uint8)).save(self.file)
        gcps=self.dir/'gcps.csv'
        gcps.write_text('col,row,x,y\n0,0,5,35\n3,0,35,35\n0,3,5,5\n3,3,35,5\n')
        r=self.execute('--gcps',gcps,'--source-crs',32650)
        self.assertLess(r['grids'][0]['gcps']['max_px'],1.e-8)
    def test_netcdf(self):
        self.file=self.dir/'heat.nc'
        with Dataset(self.file,'w') as f:
            for k,vals in [('time',[0,1]),('lat',[45,46,47]),('lon',[105,106,107])]:
                f.createDimension(k,len(vals))
                f.createVariable(k,'f8',(k,))[:]=vals
            f.createVariable('heat','f4',('time','lat','lon'))[:]=np.arange(18).reshape(2,3,3)
        self.execute('--variable','heat','--slice',1,'--source-crs',4326)
        with rio.open(self.result/'processed.tif') as d:
            self.assertEqual(d.read(1)[0,0],15)
            self.assertEqual(d.xy(0,0),(105.,47.))
    def test_rgb(self):
        self.file=self.save('rgb.tif',[self.arr,self.arr*2,self.arr*3])
        self.execute('--rgb','3,2,1')
        with rio.open(self.result/'processed.tif') as d:
            self.assertEqual(d.read(1)[1,2],18)
            self.assertTrue(np.isnan(d.read()[:,0,0]).all())
    def test_asc_img(self):
        for fmt,ext in [('HFA','img'),('AAIGrid','asc')]:
            with self.subTest(fmt=fmt):
                src=self.save('dem.'+ext,self.arr,driver=fmt)
                d,_,_,_=read_grid(src,gis.parser().parse_args(['--out','test']),{'review':[]})
                self.assertTrue(np.isnan(d[0,0,0]))
                self.assertEqual(d[0,2,2],10)
    def test_crs_conflict(self):
        with self.assertRaisesRegex(ValueError,'冲突'): self.execute('--source-crs',4326)
    def test_nodata_only(self):
        self.file=self.save('nodata.tif',np.full_like(self.arr,-999))
        with self.assertRaisesRegex(ValueError,'NoData'): self.execute()
    def test_reproject(self):
        r=self.execute('--target-crs','EPSG:4326')
        self.assertEqual(r['grid']['crs'],'EPSG:4326')
        self.assertTrue(r['grids'][0]['warped'])

    def test_folder(self):
        self.xls=self.dir/'table.xlsx'
        workbook(self.xls,{'点':pd.DataFrame({'X':[500005],'Y':[15],'站名':['S']})})
        r=self.execute('--folder',self.dir,'--point-crs',32650,vector=True)
        self.assertEqual(r['points'][0]['ok'],1)
    def test_multiple_rasters_in_folder(self):
        self.save('second.tif',self.arr)
        with self.assertRaisesRegex(ValueError,'候选'): self.execute('--folder',self.dir,vector=True)
    def test_pro_assembly(self):
        seed=self.dir/'empty.aprx'
        seed.write_bytes(b'mock')
        def worker(exe,cmd,path,out,**kw):
            self.assertEqual(cmd,'raster')
            with rio.open(out/'display_1.tif') as d:
                self.assertEqual(d.count,3)
                self.assertEqual(d.read(1)[0,0],230)
            (out/'map.aprx').write_bytes(b'test')
            (out/'layout_1.pdf').write_bytes(b'%PDF-test')
            return dict(reopened=True,layouts=['test'],features=0)
        cfg={'selected':'arcpy','python':'mock','template':str(seed)}
        with patch('raster_page.select',return_value=cfg),patch('raster_pro.worker',side_effect=worker):
            r=self.execute('--engine','arcpy')
            self.assertEqual(r['engine']['aprx'],'pro/map.aprx')
    def test_value_rejection(self):
        workbook(self.xls,{'区域':pd.DataFrame({'区划代码':['01','02'],'数值':[3,None]})})
        with self.assertRaisesRegex(ValueError,'空值'): self.execute(*self.zargs,'--excel',self.xls)
    def test_hillshade(self):
        self.file=self.save('plane.tif',np.ones((5,5))*10)
        self.execute('--terrain','hillshade')
        with rio.open(self.result/'processed.tif') as d:
            np.testing.assert_allclose(d.read(1),255/np.sqrt(2))
    def test_points_invalid_mask(self):
        workbook(self.xls,{'点':pd.DataFrame({'X':[500005],'Y':[35]})})
        with self.assertRaisesRegex(ValueError,'无有效像元'):
            self.execute('--excel',self.xls,'--point-crs',32650)

if __name__=='__main__': unittest.main()
