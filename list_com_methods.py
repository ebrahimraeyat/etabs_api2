import re

COM_FILE = r'G:\Program Files\FreeCAD 0.19\bin\Lib\site-packages\comtypes\gen\_542F7A9D_3A7D_4061_97B3_3A1276FF83BD_0_1_0.py'
f = open(COM_FILE, encoding='utf-8')
lines = f.readlines()
f.close()

def get_methods_for_class(cls_name, start_line):
    methods = []
    methods_start = start_line - 1  # already the _methods_ line (1-based -> 0-based)
    for i in range(methods_start + 1, min(methods_start + 5000, len(lines))):
        line = lines[i]
        m = re.search(r"COMMETHOD\(\[dispid\(\d+\)\].*?'(\w+)'", line)
        if m:
            methods.append(m.group(1))
        if line.strip() == ']':
            break
    return methods

classes = {
    'cPropMaterial': 4006,
    'cLoadCases': 2950,
    'cLoadPatterns': 3155,
    'cCombo': 6315,
    'cAnalysisResults': 12320,
    'cStory': 3325,
    'cGroup': 8657,
    'cSelect': 5977,
    'cAnalyze': 2585,
    'cPropFrame': 15853,
    'cView': 10519,
    'cDatabaseTables': 9862,
}

for cls_name, start in sorted(classes.items(), key=lambda x: x[1]):
    methods = get_methods_for_class(cls_name, start)
    print(f'\n=== {cls_name} ({len(methods)} methods) ===')
    for m in methods:
        print(f'  {m}')
