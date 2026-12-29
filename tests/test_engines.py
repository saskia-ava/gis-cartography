"""Exercise routing, error paths and the ArcPy protocol without needing a Pro install."""
from pathlib import Path
from types import SimpleNamespace as NS
import json, sys, tempfile, unittest
from unittest.mock import patch, Mock
import geopandas as gpd
from shapely import box
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import engines, pro_worker, gis
from sources import sha

class EngineTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.folder=Path(t.name)
        self.exe=self.folder/'python.exe'
        self.exe.touch()
        self.seed=self.folder/'blank.aprx'
        self.seed.write_bytes(b'test-template')
        self.out=self.folder/'maps'
        self.vector=self.folder/'source.gpkg'
        gpd.GeoDataFrame({'key':['01','02'],'name':['A','B']},
            geometry=[box(115,23,116,24),box(116,23,117,24)],crs=4326).to_file(self.vector)

    def args(self,*flags):
        return gis.parser().parse_args(['local','--reference',str(self.vector),'--issuer','test',
            '--version','demo','--id','key','--name','name','--out',str(self.out),*flags])

    def select_pro(self,**kw):
        return dict(requested='auto',selected='arcpy',template=str(self.seed),
                    python=str(self.exe),version='3.5',**kw)

    def test_mac_auto(self):
        with patch.object(engines,'WINDOWS',False),patch.object(engines,'worker') as w:
            self.assertEqual(engines.select()['selected'],'python')
            self.assertIsNone(engines.select('arcpy')['selected'])
            self.assertIsNone(engines.select('auto',self.seed)['selected'])
            w.assert_not_called()

    def test_no_discovery_python(self):
        with patch.object(engines,'WINDOWS',True),patch.object(engines,'candidates') as c:
            self.assertEqual(engines.select('python')['selected'],'python')
            with self.assertRaises(ValueError): engines.select('python',self.seed)
            c.assert_not_called()

    def test_windows_available(self):
        for ext in ('aprx','aptx'):
            f=self.seed.with_suffix('.'+ext)
            f.touch()
            with patch.object(engines,'WINDOWS',True),patch.object(engines,'candidates',return_value=[self.exe]), \
                 patch.object(engines,'worker',return_value={'install':'','version':'3.5'}):
                self.assertEqual(engines.select('auto',f)['selected'],'arcpy')

    def test_invalid_template(self):
        with self.assertRaises(RuntimeError): engines.find_seed(self.vector,None)
        with self.assertRaises(RuntimeError): engines.find_seed(self.folder/'missing.aprx',None)

    def test_no_license(self):
        api=Mock()
        api.GetInstallInfo.return_value={'Version':'3.6'}
        api.ProductInfo.return_value='NotInitialized'
        with self.assertRaises(RuntimeError): pro_worker.probe(api)
        api.ProductInfo.return_value='ArcView'
        self.assertEqual(pro_worker.probe(api)['version'],'3.6')
        with patch.object(engines,'WINDOWS',True),patch.object(engines,'candidates',return_value=[self.exe]), \
             patch.object(engines,'worker',side_effect=RuntimeError('license failed')):
            self.assertEqual(engines.select()['selected'],'python')
            self.assertIsNone(engines.select('arcpy')['selected'])

    def test_qa_blocks_all_renderers(self):
        broken=self.folder/'shift.gpkg'
        d=gpd.read_file(self.vector)
        d.geometry=d.translate(.01)
        d.to_file(broken)
        self.out.mkdir()
        with patch.object(engines,'select') as select:
            self.assertEqual(gis.build(self.args('--engine','arcpy','--candidate',str(broken)),{'review':[]}),2)
            select.assert_not_called()
        self.assertFalse((self.out/'pro').exists())

    def test_explicit_pro_no_silent_fallback(self):
        self.out.mkdir()
        with patch.object(engines,'select',return_value=self.select_pro()), \
             patch.object(engines,'worker',side_effect=RuntimeError('failed export')),patch('draw.page') as page:
            with self.assertRaisesRegex(RuntimeError,'failed export'):
                gis.build(self.args('--engine','arcpy'),{'review':[]})
            page.assert_not_called()

    def test_auto_fallback_incomplete_outputs(self):
        self.out.mkdir()
        r={'review':[]}
        with patch.object(engines,'select',return_value=self.select_pro()), \
             patch.object(engines,'worker',return_value=dict(reopened=True,features=1)),patch('draw.page') as page:
            self.assertEqual(gis.build(self.args(),r),0)
            self.assertEqual(r['engine']['selected'],'python')
            self.assertTrue((self.out/'pro-incomplete').is_dir())
            page.assert_called_once()

    def test_mutation_stops_fallback(self):
        self.out.mkdir()
        def change(*args,**kwargs):
            (self.out/'checked.gpkg').write_bytes(b'invalid')
            raise RuntimeError('test')
        with patch.object(engines,'select',return_value=self.select_pro()), \
             patch.object(engines,'worker',side_effect=change),patch('draw.page') as page:
            with self.assertRaisesRegex(RuntimeError,'发生变化'):
                gis.build(self.args(),{'review':[]})
            page.assert_not_called()

    def test_worker_protocol(self):
        self.out.mkdir()
        original=sha(self.seed)
        def simulate(exe,command,template,output,**kwargs):
            self.assertEqual(command,'build')
            job=json.loads((output/'job.json').read_text(encoding='utf-8'))
            self.assertEqual(job['checked_sha256'],sha(self.out/'checked.gpkg'))
            self.assertEqual(set(job['labels']),{'01','02'})
            self.assertNotEqual(job['colors']['01'],job['colors']['02'])
            self.assertIn('Lambert_Azimuthal_Equal_Area',job['wkt'])
            (output/'map.aprx').write_bytes(b'mock')
            (output/'map.pdf').write_bytes(b'%PDF-simulated')
            img=Image.new('RGB',(1500,1000),'white')
            img.paste('teal',(10,10,850,850))
            img.save(output/'map.png')
            return dict(reopened=True,features=2)
        r={'review':[]}
        with patch.object(engines,'select',return_value=self.select_pro()), \
             patch.object(engines,'worker',side_effect=simulate),patch('draw.page') as page:
            self.assertEqual(gis.build(self.args(),r),0)
            self.assertEqual(r['engine']['aprx'],'pro/map.aprx')
            self.assertEqual(sha(self.seed),original)
            self.assertTrue((self.out/'preview.png').is_file())
            page.assert_not_called()

    def test_graduated_and_unique(self):
        layer=Mock()
        layer.supports.return_value=False
        r=layer.symbology.renderer
        r.classBreaks=[Mock(),Mock()]
        pro_worker.style(layer,dict(metric='人数',values={'01':33,'02':18}))
        self.assertEqual(r.breakCount,2)
        self.assertEqual(r.classificationField,'value')
        i=Mock()
        i.values=[['01']]
        r.groups=[NS(items=[i])]
        pro_worker.style(layer,dict(metric=None,colors={'01':'#001122'},labels={'01':'海湾'}))
        self.assertEqual(i.symbol.color,{'RGB':[0,17,34,100]})
        self.assertEqual(i.label,'海湾')

    def test_worker_validates_hash_before_open(self):
        f=self.folder/'pro'
        f.mkdir()
        (f/'job.json').write_text('{"checked_sha256":"invalid"}')
        (self.folder/'checked.gpkg').write_bytes(b'changed')
        with self.assertRaisesRegex(RuntimeError,'校验记录不一致'):
            pro_worker.build(None,self.seed,f)

if __name__=='__main__': unittest.main()
