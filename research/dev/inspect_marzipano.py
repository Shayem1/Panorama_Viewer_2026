"""One-shot source inspector for marzipano (local research copy). Prints exact API details."""
import re, sys

ROOT = 'research/node_modules/marzipano/src/'

def show(path, pattern, before=100, after=2600, label=None):
    s = open(ROOT + path, encoding='utf8').read()
    m = re.search(pattern, s)
    print('=' * 20, path, '::', label or pattern, '=' * 20)
    if not m:
        print('PATTERN NOT FOUND')
        return
    i = m.start()
    print(s[max(0, i - before): i + after])

show('sources/ImageUrl.js', r'fromString\s*[:=]', label='ImageUrl.fromString')
show('sources/ImageUrl.js', r'cubeMapPreview', label='preview opts')
show('collections/WorkPool.js', r'function WorkPool|opts\.concurrency|this\._concurrency', before=50, after=900)
show('stages/Stage.js', r'progressive', before=300, after=700)
show('Viewer.js', r'createScene|sceneLimit', before=100, after=1200)
