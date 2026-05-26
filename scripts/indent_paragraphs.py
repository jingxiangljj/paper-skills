#!/usr/bin/env python3
"""
段落缩进脚本
中文论文段首添加全角空格（　），保持代码块、引用块不受影响
"""

import re
import sys
import argparse
from pathlib import Path


def indent_paragraphs(content: str) -> str:
    """为中文段落添加段首缩进"""
    lines = content.split('\n')
    result = []
    in_code_block = False
    in_quote_block = False

    for line in lines:
        # 检测代码块
        if line.strip().startswith('```'):
            in_code_block = not in_code_block
            result.append(line)
            continue

        # 检测引用块
        if line.strip().startswith('>'):
            in_quote_block = True
            result.append(line)
            continue
        elif in_quote_block and not line.strip():
            in_quote_block = False
            result.append(line)
            continue

        # 跳过代码块和引用块内的内容
        if in_code_block or in_quote_block:
            result.append(line)
            continue

        # 跳过空行、标题、列表
        stripped = line.strip()
        if (not stripped or
            stripped.startswith('#') or
            stripped.startswith('-') or
            stripped.startswith('*') or
            re.match(r'^\d+\.', stripped)):
            result.append(line)
            continue

        # 跳过已经有缩进的段落
        # 幂等性保证：本脚本只会在段首添加 2 个全角空格 U+3000，因此凡是已经
        # 以 ≥ 2 个 U+3000 开头的段落都视作"已缩进"，再次运行直接跳过，避免出现
        # 　　　　（4 个全角空格）的累积。同时保留对 ASCII 双空格缩进的兼容。
        if line.startswith('　　') or line.startswith('  '):
            result.append(line)
            continue

        # 检测是否是中文段落（包含中文字符）
        has_chinese = any('\u4e00' <= char <= '\u9fff' for char in line)

        if has_chinese and line.strip():
            # 添加全角空格缩进
            result.append('　　' + line.strip())
        else:
            result.append(line)

    return '\n'.join(result)


def main():
    parser = argparse.ArgumentParser(description='段落缩进脚本')
    parser.add_argument('--input', required=True, help='输入论文文件路径')
    parser.add_argument('--output', required=True, help='输出论文文件路径')

    args = parser.parse_args()

    input_file = Path(args.input)
    output_file = Path(args.output)

    # 读取论文内容
    try:
        with open(input_file, 'r', encoding='utf-8') as f:
            content = f.read()
    except Exception as e:
        print(f"Error: Failed to read input file: {e}", file=sys.stderr)
        sys.exit(1)

    # 添加段落缩进
    content = indent_paragraphs(content)

    # 写入输出文件
    try:
        with open(output_file, 'w', encoding='utf-8') as f:
            f.write(content)
        print(f"Success: Indented paragraphs written to {output_file}", file=sys.stderr)
    except Exception as e:
        print(f"Error: Failed to write output file: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
