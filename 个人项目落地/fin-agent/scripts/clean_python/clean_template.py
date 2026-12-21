# -*- coding: utf-8 -*-
"""
数据清洗第二步：Python 代码处理模板
输入  : MinerU 第一步输出的 Markdown（data/cleaned/_mineru/*.md）
处理  : 删页码/页眉、表格转 JSON、图片补描述、加溯源标签、统一交互格式
输出  : data/cleaned/<文件名>.md + <文件名>.tables.json

用法  : python clean_template.py <input.md> <source_file_name>
"""
import sys, re, json, os
from pathlib import Path

# ---------- 1. 删无用信息 ----------
def drop_noise(text: str) -> str:
    # 页码（单独一行的纯数字）
    text = re.sub(r'^\s*\d{1,4}\s*$', '', text, flags=re.M)
    # 常见页眉页脚（可按实际资料扩充）
    text = re.sub(r'第\s*\d+\s*页.*$', '', text, flags=re.M)
    # 装饰性分隔线
    text = re.sub(r'^[=\-_~*]{3,}$', '', text, flags=re.M)
    return text

# ---------- 2. 表格转 JSON ----------
def extract_tables(text: str):
    """识别 Markdown 表格，转成 JSON，并在原文标注占位。"""
    tables = {}
    lines = text.splitlines()
    out, i, idx = [], 0, 0
    while i < len(lines):
        if i + 1 < len(lines) and re.match(r'\s*\|.*\|\s*$', lines[i]) and re.match(r'\s*\|[-:\s|]+\|\s*$', lines[i+1]):
            # 收集表格块
            block = []
            while i < len(lines) and re.match(r'\s*\|.*\|\s*$', lines[i]):
                block.append(lines[i]); i += 1
            header = [c.strip() for c in block[0].strip('|').split('|')]
            rows = [[c.strip() for c in r.strip('|').split('|')] for r in block[2:]]
            idx += 1
            key = f'table_{idx}'
            tables[key] = {'header': header, 'rows': rows}
            out.append(f'\n[[TABLE_PLACEHOLDER:{key}]]\n')
        else:
            out.append(lines[i]); i += 1
    return '\n'.join(out), tables

# ---------- 3. 加溯源标签 ----------
def add_source(text: str, source_name: str) -> str:
    # 在每个段落（空行分隔）前加来源标记
    paras = re.split(r'\n\s*\n', text)
    tagged = [f'[来源：{source_name}] {p}' for p in paras if p.strip()]
    return '\n\n'.join(tagged)

# ---------- 4. 统一交互格式 ----------
# 与大模型交互统一 JSON，由提示词控制输出
INTERACT_SCHEMA = {
    "request": {"task": "", "data": {}, "constraints": []},
    "response": {"result": "", "reasoning": "", "sources": []}
}

def main():
    if len(sys.argv) < 3:
        print(__doc__); sys.exit(1)
    inp, src = sys.argv[1], sys.argv[2]
    text = Path(inp).read_text(encoding='utf-8')
    text = drop_noise(text)
    text, tables = extract_tables(text)
    text = add_source(text, Path(src).stem)
    out_md = Path('data/cleaned') / (Path(src).stem + '.md')
    out_tb = Path('data/cleaned') / (Path(src).stem + '.tables.json')
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(text, encoding='utf-8')
    out_tb.write_text(json.dumps(tables, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'cleaned -> {out_md} ; tables -> {out_tb}')

if __name__ == '__main__':
    main()
