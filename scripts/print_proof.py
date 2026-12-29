# Adapted from this project’s CartoBridge 1.18 print_proof.py and reference_style.py.
"""Approximate sRGB visual proofs. Keep these advisory and separate from spatial QA."""
from functools import lru_cache
from itertools import combinations
import math
import re

from PIL import Image, ImageFilter
def require(value,message):
    if not value:
        raise ValueError(message)


def rgb(value):
    return tuple(bytes.fromhex(value[1:]))


def hexrgb(values):
    return "#%02X%02X%02X"%tuple(round(v) for v in values)




# Machado, Oliveira & Fernandes (2009), severity 1, linear sRGB.
MATRICES={
    "protanopia":((.152286,1.052583,-.204868),(.114503,.786281,.099216),(-.003882,-.048116,1.051998)),
    "deuteranopia":((.367322,.860646,-.227968),(.280085,.672501,.047413),(-.011820,.042940,.968881)),
    "tritanopia":((1.255528,-.076749,-.178779),(-.078411,.930809,.147602),(.004733,.691367,.303900)),
    "gray":((.2126,.7152,.0722),)*3}


def linear(c):
    return c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4


def gamma(x):
    c=max(0,min(1,x))
    return 12.92*c if c<=.0031308 else 1.055*c**(1/2.4)-.055


def simulate(mode,values):
    if mode=="original": return values
    x=list(map(linear,values))
    return tuple(gamma(sum(v*k for v,k in zip(x,row))) for row in MATRICES[mode])


@lru_cache(maxsize=4)
def lut(mode):
    return ImageFilter.Color3DLUT.generate(33,lambda *rgb:simulate(mode,rgb))


def evaluate(colors,scale,pt=None,minimum=6,marker=None):
    require(.1<=scale<=1,"缩印比例为 0.1–1")
    require(len(colors)<=16 and all(re.fullmatch("#[a-fA-F0-9]{6}",s) for s in colors),"最多 16 个 #RRGGBB")
    modes={}
    flags=[]
    for mode in ["original",*MATRICES]:
        chips=[hexrgb([x*255 for x in simulate(mode,[v/255 for v in rgb(c)])]) for c in colors]
        close=[]
        for i,j in combinations(range(len(chips)),2):
            distance=math.dist(rgb(chips[i]),rgb(chips[j]))
            if distance<32: close.append([i+1,j+1,round(distance,2)])
        if close: flags.append(f"{mode} 下有 {len(close)} 对颜色接近")
        modes[mode]=dict(colors=chips,similar_pairs=close)
    effective=round(pt*scale,3) if pt else None
    diameter=round(marker*scale*25.4/72,3) if marker else None
    if effective is not None and effective<minimum: flags.append("缩印后最小字号低于检查阈值")
    if diameter is not None and diameter<.6: flags.append("缩印后点径小于 0.6 mm")
    missing=[]
    if not pt: missing.append("没有可靠字号，需按最终尺寸人工看图")
    if len(colors)<2: missing.append("可用颜色不足，未核验分类可分性")
    return dict(scale=scale,smallest_pt=effective,threshold_pt=minimum,marker_mm=diameter,
        modes=modes,risks=flags,unchecked=missing,advisory=True,
        method="Machado 2009 severity 100 / linear sRGB / RGB distance <32 / 1-based pairs")


