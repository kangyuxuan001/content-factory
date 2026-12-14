"""离线演示：不联网、不花 token，跑完六个阶段并打印全过程。

用途：

1. **验证环境**——装好依赖后先跑这个，能出结果说明代码没问题，
   再去看模型接口通不通（``scripts/smoke_test.py``）；
2. **答辩兜底**——现场没网 / 额度用完时，用它和前端「离线演示」模式；
3. **看流水线行为**——每个阶段做了什么校验、降级在哪里，一次全看到。

用法：

    python scripts/offline_demo.py
    python scripts/offline_demo.py "新手如何挑选咖啡机" --platforms wechat,xiaohongshu
"""

from __future__ import annotations

import argparse
import os
import sys
import textwrap

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents.mock import MockAgent  # noqa: E402
from agents.pipeline import Pipeline  # noqa: E402
from agents.types import PLATFORM_NAMES, Job, StageStatus  # noqa: E402

_STATUS = {
    StageStatus.PASSED: '通过',
    StageStatus.DEGRADED: '降级',
    StageStatus.FAILED: '失败',
}


def main() -> int:
    parser = argparse.ArgumentParser(description='离线跑一遍内容工厂流水线')
    parser.add_argument('topic', nargs='?', default='自媒体内容创作的效率提升')
    parser.add_argument('--platforms', default='wechat,xiaohongshu,douyin')
    parser.add_argument('--length', type=int, default=1200)
    parser.add_argument('--style', default='dry', choices=['dry', 'emotional', 'story'])
    args = parser.parse_args()

    platforms = tuple(p.strip() for p in args.platforms.split(',') if p.strip())
    job = Job(topic=args.topic, platforms=platforms,
              style=args.style, target_length=args.length)

    print('=' * 72)
    print(f'选题：{job.topic}')
    print(f'平台：{"、".join(PLATFORM_NAMES.get(p, p) for p in platforms)}'
          f'　风格：{job.style}　目标：{job.target_length} 字')
    print('=' * 72)

    events = []
    result = Pipeline(MockAgent()).run(job, on_event=events.append)

    print('\n【阶段执行】')
    print(f'{"阶段":<12}{"状态":<6}{"耗时":>7}  校验')
    for name, output in result.stages.items():
        parts = []
        for key, value in output.checks.items():
            if isinstance(value, dict) and '中文字数' in value:  # adapt：每个平台一条
                chars = value.get('中文字数', 0)
                # checks 的键是平台代号（wechat），打印时换回中文名
                name_cn = PLATFORM_NAMES.get(key, key)
                parts.append(f'{name_cn}={chars}字/{"达标" if value.get("达标") else "超区间"}')
            elif isinstance(value, dict):  # 合规按类别统计
                parts.append(f'{key}=' + '、'.join(f'{k}{v}' for k, v in value.items()))
            else:
                parts.append(f'{key}={value}')
        print(f'{name:<12}{_STATUS[output.status]:<6}{output.elapsed_ms:>5}ms  '
              f'{"；".join(parts)}')
        for warning in output.warnings:
            print(f'{"":<12}  ! {warning}')

    print('\n【分论点大纲】')
    for i, point in enumerate(result.outline, 1):
        print(f'  {i}. {point}')

    print('\n【标题候选（按规则打分）】')
    for item in result.titles:
        print(f'  {item["rank"]}. {item["title"]}　{item["score"]} 分')

    print('\n【正文前 200 字】（[待核实] 为事实自查标注）')
    print(textwrap.indent(result.body[:200], '  '))

    for platform, text in result.versions.items():
        head = text.splitlines()[0] if text else ''
        print(f'\n【{PLATFORM_NAMES.get(platform, platform)}版】'
              f'{len(text)} 字符　首行：{head[:40]}')

    print('\n【自查报告】')
    quality = result.stages['quality']
    print(f'  中文字数 {quality.checks.get("中文字数", 0)}　'
          f'平均句长 {quality.checks.get("平均句长", 0)}　'
          f'可疑句 {quality.checks.get("可疑句数", 0)}')
    merged = result.stages['compliance'].extra.get('merged_hits', [])
    if merged:
        for hit in merged:
            print(f'  敏感词：{hit["word"]} → 建议改为「{hit["suggestion"]}」'
                  f'（{hit["category_name"]}）')
    else:
        print('  未命中敏感词表')

    ok = not result.failed
    print('\n' + '=' * 72)
    print(f'结果：{"完成" if ok else "有阶段失败"}　'
          f'总耗时 {result.total_ms}ms　事件数 {len(events)}')
    print('=' * 72)
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
