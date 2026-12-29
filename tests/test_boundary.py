"""Run with the same environment as gis.py. No network access required."""
import unittest,sys,tempfile
from pathlib import Path
from unittest.mock import patch
import geopandas as gpd
from shapely import box,Polygon,MultiPolygon
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import gis
from sources import copy_vector
from audit import normalize,metric,transform

class Boundaries(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.ref=self.root/'ref.gpkg'
        self.input=self.root/'input.gpkg'
        self.out=self.root/'result'
        self.a=box(500000,2000000,501000,2001000)
        self.b=box(501000,2000000,502000,2001000)
        self.save(self.ref,[self.a,self.b])
    def save(self,p,geom,ids=('01','02')):
        gpd.GeoDataFrame({'id':list(ids)},geometry=geom,crs=32650).to_file(p)
    def execute(self,*extra):
        args=gis.parser().parse_args(['local','--engine','python','--reference',str(self.ref),'--id','id',
            '--issuer','test','--version','1','--candidate',str(self.input),'--out',str(self.out),*extra])
        self.out.mkdir()
        r={'review':[]}
        with patch('draw.page') as draw:
            code=gis.build(args,r)
            self.assertEqual(draw.called,code==0)
        return r
    def test_swapped_shared_border(self):
        self.save(self.input,[box(500000,2000000,501010,2001000),box(501010,2000000,502000,2001000)])
        r=self.execute()
        self.assertEqual(r['status'],'FAIL')
        self.assertEqual(r['code_failures'],['01','02'])
        self.assertLess(r['gap_m2']+r['excess_m2'],0.01)
        self.assertGreater(r['max_discrete_hausdorff_m'],9)
        self.assertTrue((self.out/'issues.gpkg').exists())
    def test_same_areas_swapped_codes(self):
        self.save(self.input,[self.b,self.a])
        self.assertEqual(self.execute()['status'],'FAIL')
    def test_missing(self):
        self.save(self.input,[self.a],['01'])
        self.assertEqual(self.execute()['code_failures'],['02'])
    def test_missing_island_even_with_large_tolerance(self):
        self.save(self.input,[MultiPolygon([self.a,box(500000,2001001,500001,2001002)]),self.b])
        self.assertEqual(self.execute('--max-m','1e6','--max-m2','1e6')['status'],'FAIL')
    def test_extra(self):
        self.save(self.input,[self.a,self.b,box(502000,2000000,503000,2001000)],['01','02','03'])
        self.assertEqual(self.execute()['code_failures'],['03'])
    def test_overlap(self):
        self.save(self.input,[box(500000,2000000,501080,2001000),self.b])
        r=self.execute()
        self.assertEqual(r['status'],'FAIL')
        self.assertEqual(r['output_topology']['overlap_pairs'],1)
    def test_external_coverage(self):
        self.save(self.input,[self.a,self.b])
        p=self.root/'mask.gpkg'
        self.save(p,[box(500000,2000000,503000,2001000)],['1'])
        r=self.execute('--mask',str(p))
        self.assertEqual(r['status'],'FAIL')
        self.assertGreater(r['gap_m2'],900000)
    def test_order_and_csv(self):
        self.save(self.input,[self.b,self.a],['02','01'])
        p=self.root/'x.csv'
        p.write_text('code,v\n02,10\n01,99\n')
        self.assertTrue(self.execute('--csv',str(p),'--value','v')['within_limits'])
        self.assertEqual(gpd.read_file(self.out/'checked.gpkg').value.to_list(),[99,10])
    def test_duplicate(self):
        self.save(self.input,[self.a,self.b],['01','01'])
        with self.assertRaises(ValueError): self.execute()
    def test_unknown_crs(self):
        with self.assertRaises(ValueError):
            normalize(gpd.GeoDataFrame({'id':[1]},geometry=[self.a]),'id')
    def test_invalid(self):
        bow=Polygon([(1,1),(2,2),(2,1),(1,2),(1,1)])
        with self.assertRaises(ValueError):
            normalize(gpd.GeoDataFrame({'id':[1]},geometry=[bow],crs=4326),'id')
    def test_pin(self):
        with self.assertRaises(ValueError):
            copy_vector(str(self.ref),self.root/'bad','0'*64)
    def test_cgcs_and_nad(self):
        for epsg,x,y in ((4490,116,39),(4269,-90,32)):
            frame=gpd.GeoDataFrame({'id':['01']},geometry=[box(x,y,x+0.1,y+0.1)],crs=epsg)
            projected=transform(frame,metric(frame))
            self.assertGreater(projected.area.sum(),1e6)
            self.assertTrue(projected.crs.geodetic_crs.equals(frame.crs))
    def test_bad_csv(self):
        self.save(self.input,[self.a,self.b])
        p=self.root/'missing.csv'
        p.write_text('code,v\n01,99\n')
        with self.assertRaises(ValueError): self.execute('--csv',str(p),'--value','v')
    def test_linked_report(self):
        import json, shutil
        from sources import sha
        self.input=self.root/'checked.gpkg'
        self.save(self.input,[self.b,self.a],['02','01'])
        old=dict(output_sha256=sha(self.input),mode='export-integrity',
                 snapshot=dict(files={'raw.gpkg':sha(self.ref)}))
        (self.root/'report.json').write_text(json.dumps(old))
        r=self.execute()
        self.assertEqual(r['mode'],'same-input')
        self.assertIn('linked_report_sha256',r)
    def test_bad_tolerance(self):
        with self.assertRaises(ValueError): self.execute('--max-m','nan')
if __name__=='__main__': unittest.main()
