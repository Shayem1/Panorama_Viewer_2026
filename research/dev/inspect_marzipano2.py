"""Inspector pass 2: template props, concurrency plumbing, createScene/Scene opts, CubeGeometry, limit.traditional."""
import re

ROOT = 'research/node_modules/marzipano/src/'

def show(path, pattern, before=60, after=1800, label=None, maxhits=1):
    s = open(ROOT + path, encoding='utf8').read()
    print('=' * 20, path, '::', label or pattern, '=' * 20)
    hits = list(re.finditer(pattern, s))
    if not hits:
        print('PATTERN NOT FOUND')
        return
    for m in hits[:maxhits]:
        i = m.start()
        print(s[max(0, i - before): i + after])
        print('-' * 40)

show('sources/ImageUrl.js', r'templateProperties\s*=|defaultCubeMapFaceOrder\s*=', label='template props / default face order')
show('sources/ImageUrl.js', r'function ImageUrlSource', label='constructor (concurrency opts?)')
show('TextureStore.js', r'WorkPool|workPool|_pool', before=40, after=600)
show('Viewer.js', r'createScene\s*=', label='createScene impl')
show('Scene.js', r'function Scene\(', label='Scene opts')
show('geometries/Cube.js', r'function CubeGeometry|_validateWithParentLevel|levels\[i\] -', before=40, after=1500)
show('views/Rectilinear.js', r'traditional\s*[:=]|resolution\s*=\s*function|minFov', label='limit.traditional / resolution')
