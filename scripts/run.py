"""Bootstrap a dedicated environment, leaving system and ArcGIS interpreters untouched."""
from pathlib import Path
import os, subprocess, sys, hashlib

base = Path(__file__).resolve().parent
req = base.parent / 'requirements.txt'
home = Path(os.getenv('GIS_SKILL_HOME', Path.home()/'.cache'/'gis-cartography'))
env = home/'venv'
exe = env/('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
stamp = env/'.requirements'
key = hashlib.sha256(req.read_bytes()).hexdigest()
sys.dont_write_bytecode=True
os.environ.setdefault("PYTHONDONTWRITEBYTECODE","1")
os.environ.setdefault("PYTHONUTF8","1")
if '--doctor' in sys.argv[1:]:
    import argparse, json
    from engines import select
    doctor = argparse.ArgumentParser(description='查看本机引擎及模板，无需下载任何地图')
    doctor.add_argument('--doctor', action='store_true')
    doctor.add_argument('--template',type=Path)
    doctor.add_argument('--engine',choices=['auto','python','arcpy'],default='auto')
    args=doctor.parse_args()
    result=select(args.engine,args.template)
    result['qa_environment_ready']=exe.is_file() and stamp.is_file() and stamp.read_text()==key
    print(json.dumps(result,ensure_ascii=False,indent=2))
    sys.exit(0 if result['selected'] else 1)
if not exe.exists() or not stamp.exists() or stamp.read_text() != key:
    if not exe.exists() and sys.version_info < (3, 11):
        sys.exit('首次安装请使用 Python 3.11–3.13 运行 scripts/run.py')
    if not exe.exists():
        subprocess.run([sys.executable, '-m','venv',str(env)],check=True)
    subprocess.run([str(exe),'-m','pip','install','--only-binary=:all:','-r',str(req)],check=True)
    stamp.write_text(key)
os.environ.setdefault('MPLCONFIGDIR', str(home/'mpl'))
sys.exit(subprocess.call([str(exe),str(base/('standards.py' if '--verify' in sys.argv[1:] else 'inspect_inputs.py' if '--inspect' in sys.argv[1:] else 'gis.py')),*sys.argv[1:]]))
