# Build inside the isolated staging directory only.
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, copy_metadata

datas = [('endpoint.json', '.'), ('template.txt', '.')] + collect_data_files('pymobiledevice3')
for package in ('pymobiledevice3', 'cryptography', 'pyimg4', 'apple_compress'):
    datas += copy_metadata(package)
a = Analysis(['join_usb.py'], datas=datas,
    excludes=['IPython', 'jedi', 'tkinter', 'pytest', 'matplotlib', 'notebook'])
# Python distributions may record the private install prefix in sysconfig.
# Compile the sanitized module instead of reusing Analysis's cached code object.
pure = []
for name, filename, kind in a.pure:
    if name.startswith('_sysconfigdata') and filename and filename.endswith('.py'):
        sanitized = Path(name + '.py').absolute()
        sanitized.write_text(Path(filename).read_text().replace(str(Path.home()), '/opt/portable'))
        filename = str(sanitized)
    pure.append((name, filename, kind))
pyz = PYZ(pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='JoinAgent', console=True, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name='JoinAgent', upx=False)
