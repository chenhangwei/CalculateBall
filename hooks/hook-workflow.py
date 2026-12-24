# 覆盖 _pyinstaller_hooks_contrib 自带的 hook-workflow.py：
# 本项目的 workflow.py 为本地模块而非 PyPI 第三方包 workflow，避免 copy_metadata('workflow') 报错。
datas = []
hiddenimports = []
