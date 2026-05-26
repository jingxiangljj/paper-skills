#!/usr/bin/env python3
"""
图片清理脚本
验证图片 URL 存在性，删除假图（404），去重，重新编号
"""

import re
import sys
import argparse
from pathlib import Path
from typing import List, Tuple


def extract_images(content: str) -> List[Tuple[str, str, str]]:
    """提取论文中的所有图片引用
    返回: [(完整匹配, alt_text, url), ...]
    """
    pattern = r'(!\[([^\]]*)\]\(([^)]+)\))'
    return re.findall(pattern, content)


def check_local_image(image_path: str, base_dir: Path) -> bool:
    """检查本地图片是否存在"""
    full_path = base_dir / image_path
    return full_path.exists()


def clean_images(content: str, base_dir: Path) -> str:
    """清理图片：验证存在性、去重、重新编号"""
    images = extract_images(content)

    if not images:
        print("No images found in document", file=sys.stderr)
        return content

    print(f"Found {len(images)} image references", file=sys.stderr)

    seen_urls = set()
    valid_images = []
    removed_count = 0
    dedup_count = 0

    for full_match, alt_text, url in images:
        # 跳过网络图片的存在性检查（MVP 阶段只检查本地图片）
        is_remote = url.startswith('http://') or url.startswith('https://')

        if not is_remote:
            # 检查本地图片是否存在
            if not check_local_image(url, base_dir):
                print(f"  Removing missing image: {url}", file=sys.stderr)
                content = content.replace(full_match, f"[图片缺失: {alt_text}]")
                removed_count += 1
                continue

        # 去重
        if url in seen_urls:
            print(f"  Removing duplicate image: {url}", file=sys.stderr)
            content = content.replace(full_match, "", 1)
            dedup_count += 1
            continue

        seen_urls.add(url)
        valid_images.append((full_match, alt_text, url))

    # 重新编号图片
    figure_num = 1
    for full_match, alt_text, url in valid_images:
        # 替换 alt_text 中的图片编号
        new_alt = re.sub(r'图\s*\d+', f'图 {figure_num}', alt_text)
        if new_alt == alt_text and not re.search(r'图\s*\d+', alt_text):
            new_alt = f"图 {figure_num} {alt_text}"

        new_match = f"![{new_alt}]({url})"
        if new_match != full_match:
            content = content.replace(full_match, new_match, 1)
        figure_num += 1

    print(f"Result: {len(valid_images)} valid, {removed_count} removed, {dedup_count} deduplicated", file=sys.stderr)
    return content


def main():
    parser = argparse.ArgumentParser(description='图片清理脚本')
    parser.add_argument('--input', required=True, help='输入论文文件路径')
    parser.add_argument('--output', required=True, help='输出论文文件路径')

    args = parser.parse_args()

    input_file = Path(args.input)
    output_file = Path(args.output)

    # 推断基础目录（项目目录）
    base_dir = input_file.parent.parent

    # 读取论文内容
    try:
        with open(input_file, 'r', encoding='utf-8') as f:
            content = f.read()
    except Exception as e:
        print(f"Error: Failed to read input file: {e}", file=sys.stderr)
        sys.exit(1)

    # 清理图片
    content = clean_images(content, base_dir)

    # 写入输出文件
    try:
        with open(output_file, 'w', encoding='utf-8') as f:
            f.write(content)
        print(f"Success: Cleaned images written to {output_file}", file=sys.stderr)
    except Exception as e:
        print(f"Error: Failed to write output file: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
