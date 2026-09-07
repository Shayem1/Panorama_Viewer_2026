import re, html
t = open('sf_hugin.html', encoding='utf-8', errors='ignore').read()   # saved SourceForge files page, run from this dir
links = sorted(set(re.findall(r'href="([^"]+)"', t)))
for l in links:
    if 'files' in l.lower() or '.exe' in l.lower() or 'hugin' in l.lower():
        print(html.unescape(l))
print('---total hrefs:', len(links))
