"""Select the renderer without importing ArcPy into the QA interpreter."""
from pathlib import Path
import json
import os
import subprocess
import sys

WORKER = Path(__file__).with_name('pro_worker.py').resolve()
WINDOWS = sys.platform == 'win32'


def candidates():
    override = os.environ.get('ARCGIS_PRO_PYTHON')
    if override:
        yield Path(override).expanduser()
        return
    import winreg
    roots = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r'SOFTWARE\ESRI\ArcGISPro', 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
                roots.append(Path(winreg.QueryValueEx(key, 'InstallDir')[0]))
        except OSError:
            pass
    local = Path(os.environ.get('LOCALAPPDATA', Path.home()/'AppData/Local'))
    roots.extend([Path(os.environ.get('ProgramFiles', 'C:/Program Files'))/'ArcGIS/Pro',
                  local/'Programs/ArcGIS/Pro', local/'ESRI/ArcGISPro'])
    for root in dict.fromkeys(roots):
        yield root/'bin/Python/envs/arcgispro-py3/python.exe'


def worker(exe, *args, timeout):
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(
        ('VIRTUAL_ENV','CONDA','PYTHON','PROJ_','GDAL_','MPLCONFIG'))}
    cmd = [str(exe), '-I', '-B', '-X', 'utf8', str(WORKER), *map(str,args)]
    try:
        p = subprocess.run(cmd, cwd=exe.parent, env=env, timeout=timeout, capture_output=True)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f'ArcPy 子进程不可用或超时 ({exc})') from exc
    for line in reversed(p.stdout.splitlines()):
        if line.startswith(b'GIS_RESULT='):
            result = json.loads(line.split(b'=',1)[1])
            if p.returncode or 'error' in result:
                raise RuntimeError(result.get('error', 'ArcPy 运行失败'))
            return result
    raise RuntimeError(f'ArcPy 未返回结果 (exit {p.returncode})，请检查 Pro 环境与授权')


def find_seed(explicit, install):
    chosen = explicit or os.environ.get('GIS_PRO_TEMPLATE')
    if chosen:
        f = Path(chosen).expanduser().resolve()
        if f.suffix.lower() not in ('.aprx','.aptx') or not f.is_file():
            raise RuntimeError('指定的 .aprx / .aptx 模板不存在或格式不符')
        return f
    home = Path(os.environ.get('GIS_SKILL_HOME', Path.home()/'.cache/gis-cartography'))
    for f in (home/'blank.aprx',home/'blank.aptx'):
        if f.is_file():
            return f.resolve()
    if install and Path(install).is_absolute():
        resources = Path(install)/'Resources'
        for name in ('Blank.aptx','Map.aptx','Blank.aprx','Map.aprx'):
            for f in sorted(resources.rglob(name)):
                if f.is_file() and 'template' in str(f.parent).lower():
                    return f.resolve()
    raise RuntimeError('未找到空白工程，请用 --template 传入可信的 .aprx 或 .aptx')


def select(engine='auto', template=None):
    state = {'requested':engine,'selected':None}
    if engine == 'python':
        if template:
            raise ValueError('--template 与 --engine python 不兼容')
        return dict(state, selected='python', reason='明确选择开源引擎')
    errors = []
    if WINDOWS:
        for exe in candidates():
            if not exe.is_absolute() or exe.name.lower()!='python.exe' or not exe.is_file():
                continue
            try:
                info = worker(exe, 'probe', timeout=90)
                seed = find_seed(template, info.get('install'))
                return dict(state, selected='arcpy', python=str(exe), template=str(seed), **info)
            except RuntimeError as exc:
                errors.append(str(exc))
        reason = ' / '.join(errors) or '未找到 ArcGIS Pro Python，检查 ARCGIS_PRO_PYTHON'
    else:
        reason = '本机非 Windows，无法运行本地 ArcGIS Pro'
    strict = engine=='arcpy' or template is not None
    return dict(state, selected=None if strict else 'python', reason=reason)


def render(a, data, report, title, credit, version, metric, mode):
    """Called only after reading back and auditing checked.gpkg."""
    from sources import sha, write
    from PIL import Image
    out = a.out.resolve()
    cfg = select(a.engine,a.template)
    report['engine'] = cfg
    if not cfg['selected']:
        raise RuntimeError(cfg['reason'])
    if cfg['selected']=='arcpy':
        if a.fit_print:
            raise ValueError('--fit-print 需要 Python 图面，原生 Pro 布局请在工程内调整字号')
        from styling import district_colors
        from shutil import copyfile
        seed = Path(cfg['template'])
        pro = out/'pro'
        pro.mkdir()
        cfg['template_sha256'] = sha(seed)
        job = dict(dpi=a.dpi,title=title,credit=credit,version=version,metric=metric,
                   checked_sha256=report['output_sha256'],mode=mode,review=bool(report['review']),
                   wkt=data.crs.to_wkt(version='WKT1_ESRI'),
                   labels=data.label.to_dict(), colors={} if metric else district_colors(data),
                   values=data['value'].to_dict() if metric else {})
        write(pro/'job.json',job)
        try:
            info = worker(Path(cfg['python']), 'build', seed, pro, timeout=900)
            if not info.get('reopened') or info.get('features')!=len(data):
                raise RuntimeError('APRX 回读校验未完成')
            if not (pro/'map.aprx').stat().st_size:
                raise RuntimeError('APRX 为空')
            with (pro/'map.pdf').open('rb') as f:
                if f.read(5)!=b'%PDF-':
                    raise RuntimeError('ArcGIS PDF 输出异常')
            with Image.open(pro/'map.png') as im:
                im.load()
                lo,hi=im.convert('L').getextrema()
                if im.format!='PNG' or min(im.size)<1000 or lo==hi:
                    raise RuntimeError('ArcGIS PNG 为空或分辨率不足')
                im.thumbnail((1300,860))
                im.save(pro/'preview.png')
            cfg.update(info)
        except (RuntimeError, OSError, ValueError) as exc:
            cfg['render_error'] = str(exc)
            pro.rename(out/'pro-incomplete')
            if a.engine!='auto' or a.template is not None:
                raise
            cfg.update(selected='python',reason=f'ArcGIS 导出失败，已退回开源引擎：{exc}')
        finally:
            if sha(seed)!=cfg['template_sha256'] or sha(out/'checked.gpkg')!=report['output_sha256']:
                raise RuntimeError('工程模板或已核验的边界文件发生变化，停止交付')
        if cfg['selected']=='arcpy':
            for f in ('map.pdf','map.png','preview.png'):
                copyfile(pro/f,out/f)
            cfg['aprx']='pro/map.aprx'
            return
    from draw import page
    page(data,out,title,credit,version,metric,report['review'],mode,dpi=a.dpi,report=report)
