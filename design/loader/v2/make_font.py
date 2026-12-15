import sys
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer
src, out = sys.argv[1], sys.argv[2]
axes = dict(a.split('=') for a in sys.argv[3:])
f = TTFont(src)
print([ (a.axisTag,a.minValue,a.defaultValue,a.maxValue) for a in f['fvar'].axes])
loc = {k: float(v) for k,v in axes.items()}
for a in f['fvar'].axes:
    loc.setdefault(a.axisTag, a.defaultValue)
inst = instancer.instantiateVariableFont(f, loc)
inst.flavor = None
inst.save(out)
