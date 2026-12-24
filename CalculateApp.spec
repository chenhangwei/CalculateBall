# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files

db_datas = [
    ('wind.db', '.'),
    ('Cable.db', '.'),
    ('Film.db', '.'),
    ('Tube.db', '.'),
] + collect_data_files('docx') + collect_data_files('pptx')  # python-docx / python-pptx 默认模板

a = Analysis(
    ['CalculateApp.py'],
    pathex=[],
    binaries=[],
    datas=db_datas,
    hiddenimports=[
        'report_docx', 'report_pptx', 'dxf_export', 'aerostat_sizing', 'sizing_dialog',
        'aerostat_3d', 'aerostat_audio', 'aerostat_cutting', 'aerostat_thermal', 'design_studio', 'i18n', 'intelligent_assistant',
        'advanced_dynamics', 'gust_dynamics', 'ground_system', 'material_db', 'hull_safety', 'weather_loads', 'project_files', 'credibility', 'credibility_panel',
        'PIL.GifImagePlugin', 'xlsxwriter', 'check_matrix', 'guidance', 'matrix_panel', 'scheme_compare', 'table_tools', 'workflow',
    ],
    hookspath=['hooks'],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tensorflow',
        'keras',
        'torch',
        'torchvision',
        'grpc',
        'cv2',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='CalculateApp',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['airship.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='CalculateApp',
)
