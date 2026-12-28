#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
日语 AI 语音生成：按 ja_list.json，用微软 Edge TTS（ja-JP-NanamiNeural，女声）给每条文字生成一个 mp3。

  文件名 = 编号.mp3（编号由网页实际朗读的文字算出，网页按编号找文件）
  已经生成过的文件会跳过 → 以后网站加了新内容，重新跑一遍只会生成新增的
  最后写出 manifest.txt（所有编号，一行一个），网页靠它知道哪些文字有 AI 语音

用法（在 audio 文件夹里）：
  pip3 install edge-tts            （Mac 上 pip 报错就加 --break-system-packages）
  python3 gen_audio.py             生成到 ./ja 文件夹
  python3 gen_audio.py --manifest  只重新写 manifest.txt

上传到 Cloudflare R2（和英语站同一个桶，放在 ja/ 目录下）：
  rclone copy ja r2:ielts-audio/ja --transfers 16 --progress --s3-no-check-bucket
"""
import asyncio
import json
import os
import sys

import edge_tts

VOICE = 'ja-JP-NanamiNeural'   # 日语女声（自然、清楚）
RATE = '-5%'                   # 稍微慢一点，适合学习（网站原来的系统语音是 0.95 倍速）
HERE = os.path.dirname(os.path.abspath(__file__))
LIST = os.path.join(HERE, 'ja_list.json')
OUT = os.path.join(HERE, 'ja')
CONCURRENCY = 8                # 同时生成 8 条；太多会被微软限流


def write_manifest(items):
    """manifest.txt：第一行「#size 总字节数」（网页显示"全部约 xx MB"），后面是已经生成好的编号，一行一个。"""
    ids, size = [], 0
    for it in items:
        p = os.path.join(OUT, it['id'] + '.mp3')
        if os.path.exists(p):
            ids.append(it['id'])
            size += os.path.getsize(p)
    # fixed.json：{编号: 第几版修正}。读错后重新生成过的语音记在这里，
    # 写成「#fix 版本 编号」，网页看到后会把手机里的旧版换成新版
    fix_path = os.path.join(HERE, 'fixed.json')
    fixed = json.load(open(fix_path, encoding='utf-8')) if os.path.exists(fix_path) else {}
    have = set(ids)
    fix_lines = [f'#fix {rev} {i}' for i, rev in fixed.items() if i in have]
    with open(os.path.join(OUT, 'manifest.txt'), 'w') as f:
        f.write('\n'.join([f'#size {size}'] + fix_lines + ids) + '\n')
    print(f'manifest.txt：{len(ids)} 条，共 {size / 1048576:.0f} MB')


async def one(it, sem, stat):
    path = os.path.join(OUT, it['id'] + '.mp3')
    async with sem:
        for attempt in range(4):                  # 网络抖动就重试，最多 4 次
            try:
                tmp = path + '.part'               # 先写临时文件，成功了再改名，避免留下半截文件
                await edge_tts.Communicate(it['tts'], VOICE, rate=RATE).save(tmp)
                if os.path.getsize(tmp) < 500:     # 太小 = 没生成出声音
                    raise RuntimeError('empty audio')
                os.replace(tmp, path)
                stat['ok'] += 1
                break
            except Exception as e:
                if attempt == 3:
                    stat['fail'].append((it['id'], it['tts'], str(e)[:80]))
                await asyncio.sleep(2 * (attempt + 1))
        done = stat['ok'] + len(stat['fail'])
        if done % 100 == 0 or done == stat['total']:
            print(f"\r{done}/{stat['total']}  失败 {len(stat['fail'])}", end='', flush=True)


async def main():
    items = json.load(open(LIST, encoding='utf-8'))
    os.makedirs(OUT, exist_ok=True)
    if '--manifest' in sys.argv:
        write_manifest(items)
        return
    todo = [it for it in items if not os.path.exists(os.path.join(OUT, it['id'] + '.mp3'))]
    print(f'共 {len(items)} 条，已有 {len(items) - len(todo)} 条，这次生成 {len(todo)} 条')
    stat = {'ok': 0, 'fail': [], 'total': len(todo)}
    sem = asyncio.Semaphore(CONCURRENCY)
    await asyncio.gather(*(one(it, sem, stat) for it in todo))
    print()
    for f in stat['fail'][:20]:
        print('失败：', f)
    write_manifest(items)


if __name__ == '__main__':
    asyncio.run(main())
