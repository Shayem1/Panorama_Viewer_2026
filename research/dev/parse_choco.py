import re
t = open('choco_hugin.xml', encoding='utf-8').read()   # saved choco hugin feed XML, run from this dir
ids = re.findall(r'<title>(.*?)</title>', t)
print('titles:', ids[:5])
# d:Version attributes look like: m:type="Edm.String" m:serializedVersion="V1" Version="2023.0.0"
vers = sorted(set(re.findall(r'Version="([\d][^"]*)"', t)))
print('versions sample:', vers[-8:])
