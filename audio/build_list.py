#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把「网站会朗读的所有文字」整理成生成清单 ja_list.json。

输入：ja_texts.json —— 每条是 [key] 或 [key, mk]
  key = 网站实际交给朗读函数的文字（通常是全假名，比如「しあいにまけたこうはいをなぐさめた。」）
  mk  = 带汉字和注音的原文（比如「試合(しあい)に負(ま)けた後輩(こうはい)を[[慰(なぐさ)めた]]。」）

输出：ja_list.json —— 每条是 {"id": 编号, "key": key, "tts": 交给 AI 语音的文字}
  id  = key 的 FNV-1a 64 位哈希（16 位十六进制），网页用同样的算法算编号，按编号找 mp3
  tts = 尽量用「带汉字」的写法（AI 语音读汉字句子，语调更自然）；
        但汉字读音可能和网站注的读音不一样（比如 御 读 お/ご/おん），
        所以用日语词典（MeCab + UniDic）检查：读音对得上的汉字保留，对不上的那几处换成假名；
        怎么换都对不上，就整句用假名（和系统语音一样，保证不读错）。

用法：python3 build_list.py ja_texts.json ja_list.json
需要：pip3 install fugashi unidic-lite
"""
import json
import os
import re
import sys
import unicodedata

import fugashi

TAGGER = fugashi.Tagger()

# 汉字串 + （假名）  —— 和网站 sayEx 里的正则一样
RUBY = re.compile(r'([一-鿿々〆ヶ]+)\(([ぁ-ゖー]+)\)')
# 网站里的标记：[[重点]]、{{n1:…}} 之类，朗读前要去掉
MARKS = re.compile(r'\[\[|\]\]|\{\{n?\d+:|\}\}')


# read_fix.json：实际听出来 AI 会读错的地方（词典读对了，但 AI 语音读错，比如 塵(ごみ) 读成「ちり」）
#   always：这些「汉字(读音)」不管出现在哪句，都改用假名交给 AI
#   only  ：{编号: [第几个注音汉字]}，只有这一句里会读错，只改这一处
#   text  ：{编号: 文字}，直接指定交给 AI 的文字（比如开头的助词「は」写成「わ」）
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'read_fix.json'), encoding='utf-8') as f:
    FIX = json.load(f)
ALWAYS = set(FIX['always'])


def norm_key(t):
    """编号用的规范化：Unicode 统一成 NFC，去掉所有空白。网页里用一模一样的规则。"""
    return re.sub(r'\s+', '', unicodedata.normalize('NFC', t))


def fnv(s):
    """FNV-1a 64 位哈希：和英语站同一个算法，结果是 16 位十六进制字符串。"""
    h = 0xcbf29ce484222325
    for b in s.encode('utf-8'):
        h ^= b
        h = (h * 0x100000001b3) & 0xffffffffffffffff
    return format(h, '016x')


def kata2hira(s):
    """片假名 → 平假名（词典给的读音是片假名）。"""
    return ''.join(chr(ord(c) - 0x60) if 'ァ' <= c <= 'ヶ' else c for c in s)


def only_kana(s):
    """只留假名（和长音 ー），用来比较两个读音是否一样，标点、空格都不算。"""
    return re.sub(r'[^ぁ-ゖー]', '', kata2hira(s))


def reading(text):
    """用词典读一遍这句话，返回平假名读音。读不出来的词（外来语、符号）就用原样。"""
    out = []
    for w in TAGGER(text):
        k = w.feature.kana if hasattr(w.feature, 'kana') else None
        out.append(k if k and k != '*' else w.surface)
    return only_kana(''.join(out))


def dist(a, b):
    """编辑距离：两个读音差几个字（越小越接近）。"""
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def tts_text(key, mk, clip_id=''):
    """决定交给 AI 语音的文字。clip_id = 这条语音的编号，用来查 read_fix.json 里的单独修正。"""
    if clip_id in FIX['text']:
        return FIX['text'][clip_id]
    if not mk:
        return key                                   # 没有带汉字的原文（本来就是假名）
    mk = MARKS.sub('', mk)
    spans = list(RUBY.finditer(mk))
    if not spans:
        return key
    target = only_kana(key)                          # 网站认定的正确读音
    only = FIX['only'].get(clip_id, [])
    # 每个注音汉字：True = 换成假名。AI 会读错的，一开始就定为假名
    use_kana = [m.group(0) in ALWAYS or i in only for i, m in enumerate(spans)]

    def build():
        parts, last = [], 0
        for i, m in enumerate(spans):
            parts.append(mk[last:m.start()])
            parts.append(m.group(2) if use_kana[i] else m.group(1))
            last = m.end()
        parts.append(mk[last:])
        return ''.join(parts)

    best = dist(reading(build()), target)
    if best == 0:
        return build()                               # 全部汉字都读对了
    # 一个一个试：把某个汉字换成假名，读音更接近就保留这个替换
    for i in range(len(spans)):
        if use_kana[i]:
            continue                                 # 已经是假名了
        use_kana[i] = True
        d = dist(reading(build()), target)
        if d < best:
            best = d
            if best == 0:
                break
        else:
            use_kana[i] = False
    return build() if best == 0 else key            # 还是对不上：整句用假名


def main():
    src, dst = sys.argv[1], sys.argv[2]
    rows = json.load(open(src, encoding='utf-8'))
    out, seen, mixed = [], set(), 0
    for r in rows:
        key = norm_key(r[0])
        if not key:
            continue
        i = fnv(key)
        if i in seen:
            continue
        seen.add(i)
        t = tts_text(key, r[1] if len(r) > 1 else None, i)
        if t != key:
            mixed += 1
        out.append({'id': i, 'key': key, 'tts': t})
    json.dump(out, open(dst, 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
    print(f'{len(out)} 条，其中 {mixed} 条用带汉字的写法（其余用假名）')


if __name__ == '__main__':
    main()
