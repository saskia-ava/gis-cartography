"""Acceptance cases for CartoBridge-inspired review and numeric content checks."""
import json
from pathlib import Path
import sys, tempfile, unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import test_raster
import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio as rio
from shapely.geometry import box
from pyproj import CRS, Transformer
import gis
from standards import verify,center_scale
from sheets import workbook
from inspect_inputs import files

class Standards(unittest.TestCase):
    setUp=test_raster.Raster.setUp
    execute=test_raster.Raster.execute
    save=test_raster.Raster.save

    def points(self,**extra):
        workbook(self.xls,{'数据':pd.DataFrame(dict(X=[500015,500025],Y=[35,25],**extra))})
        return ['--excel',self.xls,'--point-crs','32650']
    def test_point_zone(self):
        r=self.execute(*self.zargs,*self.points(所属=['01','02']), '--point-zone','所属')
        self.assertEqual(r['membership']['mismatches'],0)
        self.assertEqual(gpd.read_file(self.result/'points.gpkg').zone_codes.tolist(),['01','02'])
    def test_wrong_zone(self):
        with self.assertRaisesRegex(ValueError,'申报分区'):
            self.execute(*self.zargs,*self.points(所属=['01','01']),'--point-zone','所属')
    def test_shared_boundary(self):
        workbook(self.xls,{'表':pd.DataFrame(dict(X=[500020],Y=[35],所属=['02']))})
        r=self.execute(*self.zargs,'--excel',self.xls,'--point-crs',32650,'--point-zone','所属')
        self.assertEqual(r['membership']['multiple'],1)
    def test_cell_center_cannot_replace_polygon(self):
        clip=self.dir/'clip.gpkg'
        gpd.GeoDataFrame(geometry=[box(500014,0,500040,40)],crs=32650).to_file(clip)
        workbook(self.xls,{'表':pd.DataFrame(dict(X=[500011,500035],Y=[15,5]))})
        r=self.execute('--clip',clip,'--allow-outside','--excel',self.xls,'--point-crs',32650)
        self.assertEqual(r['points'][0]['ok'],1)
        t=pd.read_excel(self.result/'statistics.xlsx',sheet_name='点位取值')
        self.assertTrue(np.isnan(t.栅格取值[0]))
        self.assertEqual(t.匹配状态[0],'矢量区域外')
    def test_year_filter(self):
        r=self.execute(*self.points(年份=[2024,2025],降水量=[1,3]),'--year','2025','--expect-rows',1)
        self.assertEqual(r['table']['input_rows'],2)
        self.assertEqual(r['table']['value'],'降水量')
        self.assertEqual(gpd.read_file(self.result/'points.gpkg').value.tolist(),[3])
    def test_year_is_not_measurement(self):
        r=self.execute(*self.points(年份=[2024,2024]))
        self.assertIsNone(r['table']['value'])
    def test_no_mixed_years(self):
        with self.assertRaisesRegex(ValueError,'--year'):
            self.execute(*self.points(年份=[2019,2022]))
    def test_row_count(self):
        with self.assertRaisesRegex(ValueError,'预期'):
            self.execute(*self.points(),'--expect-rows',3)
    def test_units_conflict(self):
        second=self.save('b.tif',self.arr+3)
        for file,unit in [(self.file,'m'),(second,'ft')]:
            with rio.open(file,'r+') as ds: ds.set_band_unit(1,unit)
        with self.assertRaisesRegex(ValueError,'单位冲突'):
            self.execute(second)
        self.assertFalse((self.result/'difference.tif').exists())
    def test_legend_conflict(self):
        with self.assertRaisesRegex(ValueError,'图例单位'):
            self.execute('--raster-unit','mm','--raster-legend','降雨量（m）')
    def test_vertical_units(self):
        with self.assertRaisesRegex(ValueError,'z-factor'):
            self.execute('--terrain','slope','--raster-unit','ft')
    def check_file(self):
        f=self.dir/'points.csv'
        f.write_text('col,row,x,y\n0,0,500005,35\n1,0,500015,35\n2,3,500025,3\n')
        return f
    def test_check_error(self):
        r=self.execute('--checkpoints',self.check_file(),'--max-check-px',.25)
        self.assertAlmostEqual(r['checkpoints']['max_px'],.2)
        self.assertAlmostEqual(r['checkpoints']['rmse_px'],.2/np.sqrt(3))
    def test_check_fail(self):
        with self.assertRaisesRegex(ValueError,'独立检查点'):
            self.execute('--checkpoints',self.check_file(),'--max-check-px',.1)
        self.assertTrue((self.result/'checkpoints.csv').exists())
        self.assertFalse((self.result/'map.png').exists())
    def test_class_bounds(self):
        r=self.execute('--breaks','1,5,10,15')
        self.assertEqual([v['像元数'] for v in r['class_counts']],[4,5,6])
        self.assertEqual(len(set(r['chips'])),3)
    def test_center_scale(self):
        for epsg,x,y,width in [(32650,510000,3300000,120000),(4326,10,68,5),(3857,50000,8000000,700000)]:
            crs=CRS(epsg)
            sc=center_scale(crs,x,y,width)
            d=width*sc['fraction']/2
            tr=Transformer.from_crs(crs,4326,always_xy=True)
            actual=crs.geodetic_crs.get_geod().inv(*tr.transform(x-d,y),*tr.transform(x+d,y))[2]
            self.assertAlmostEqual(actual,sc['step_m']*sc['segments'],places=5)
    def test_search_skips_output_hidden_and_symlink(self):
        hidden=self.dir/'.secret'
        hidden.mkdir()
        (hidden/'x.csv').touch()
        old=self.dir/'old'
        old.mkdir()
        (old/'manifest.json').touch()
        (old/'stats.xlsx').touch()
        inside=self.dir/'study'
        inside.mkdir()
        (inside/'real.csv').touch()
        (inside/'alias.csv').symlink_to(self.file)
        self.assertEqual(set(files(self.dir,True)),{self.file,self.z,inside/'real.csv'})
    def test_strict_print_and_manifest(self):
        args=['gis','--raster',str(self.file),'--raster-unit','m','--issuer','模拟','--version','v3',
              '--out',str(self.result),'--engine','python','--strict','--dpi','150','--print-width-mm','100']
        with patch.object(sys,'argv',args),patch('builtins.print'):
            self.assertEqual(gis.main(),3)
        r=json.loads((self.result/'report.json').read_text())
        self.assertEqual(r['status'],'REVIEW')
        self.assertLess(r['print_proof']['smallest_pt'],6)
        self.assertGreater(verify(self.result),8)
        (self.result/'map.pdf').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'map.pdf'): verify(self.result)
    def test_output_units(self):
        self.execute('--raster-unit','m')
        with rio.open(self.result/'processed.tif') as data:
            self.assertEqual(data.units[0],'m')
    def test_partial_units(self):
        second=self.save('b.tif',self.arr+3)
        with rio.open(second,'r+') as ds: ds.set_band_unit(1,'m')
        with self.assertRaisesRegex(ValueError,'部分时期'):
            self.execute(second)
    def test_reused_check(self):
        from content import checkpoints
        from types import SimpleNamespace
        f=self.check_file()
        args=SimpleNamespace(checkpoints=f,gcps=f)
        with self.assertRaisesRegex(ValueError,'拟合控制点'):
            checkpoints(args,dict(grids=[dict(width=4,height=4)]))
    def test_fit_print(self):
        args=['gis','--raster',str(self.file),'--raster-unit','m','--issuer','模拟','--version','v3',
              '--out',str(self.result),'--engine','python','--dpi','150','--print-width-mm','180','--fit-print']
        with patch.object(sys,'argv',args),patch('builtins.print'):
            self.assertEqual(gis.main(),0)
        r=json.loads((self.result/'report.json').read_text())
        self.assertGreaterEqual(r['print_proof']['smallest_pt'],6.19)
