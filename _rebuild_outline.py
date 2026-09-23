"""一次性脚本：从原始 应用随机过程.pdf 生成大纲可编辑的新 PDF。

背景：
- 项目 metadata_extractor 把目录误定位到 PDF page 17-20（实际是 section 1.3 正文）。
- qwen_vl_extract 因此抽取了公式/习题，破坏了 outline。
- 本脚本直接构造正确的目录条目，绕开错乱的 LLM 步骤。

输出：C:\\Users\\wpw\\Downloads\\应用随机过程_with_toc.pdf
"""

import sys
from pathlib import Path
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

import pikepdf
from datetime import datetime

# 源 PDF（原始文件）
SRC = Path(r'C:\Users\wpw\Downloads\应用随机过程 (钱伟民, 梁汉营, 杨国庆) .pdf')
DST = Path(r'C:\Users\wpw\Downloads\应用随机过程_with_toc.pdf')

# 实际目录信息（从 PDF 物理 page 7-8 读出）
TOC_START_PAGE = 7   # 物理 PDF 页码：目录起始页（PDFNumber 7）
CONTENT_START_PAGE = 9  # 物理 PDF 页码：第一章预备知识 = PDFNumber 9

# TOC 条目（从目录两页抄录），数字为印刷页码
# 层级约定：1 = 顶级（章/参考文献/答案），2 = 节，3 = "习题x"/"部分习题参考答案"/"参考文献" 等与章同级
TOC = [
    # 第一章 预备知识 ............. 1
    {"text": "第一章 预备知识", "number": 1, "level": 1},
    {"text": "1.1 特征函数", "number": 1, "level": 2},
    {"text": "1.2 多元正态分布", "number": 7, "level": 2},
    {"text": "1.3 条件分布与条件期望", "number": 9, "level": 2},
    {"text": "习题一", "number": 12, "level": 2},

    # 第二章 随机过程的基本概念 .... 13
    {"text": "第二章 随机过程的基本概念", "number": 13, "level": 1},
    {"text": "2.1 随机过程的定义", "number": 13, "level": 2},
    {"text": "2.2 随机过程的分布", "number": 15, "level": 2},
    {"text": "2.3 随机过程的数字特征", "number": 18, "level": 2},
    {"text": "2.4 二维随机过程和复值随机过程", "number": 21, "level": 2},
    {"text": "2.5 几类常用的随机过程", "number": 26, "level": 2},
    {"text": "习题二", "number": 30, "level": 2},

    # 第三章 泊松过程、更新过程与布郎运动 ... 33
    {"text": "第三章 泊松过程、更新过程与布郎运动", "number": 33, "level": 1},
    {"text": "3.1 计数过程和泊松过程", "number": 33, "level": 2},
    {"text": "3.2 泊松过程的模拟、检验和参数估计", "number": 40, "level": 2},
    {"text": "3.3 非齐次泊松过程和复合泊松过程", "number": 43, "level": 2},
    {"text": "3.4 更新过程", "number": 47, "level": 2},
    {"text": "3.5 布郎运动", "number": 52, "level": 2},
    {"text": "3.6 布郎运动的变形与推广", "number": 55, "level": 2},
    {"text": "习题三", "number": 58, "level": 2},

    # 第四章 马尔可夫链 ............ 60
    {"text": "第四章 马尔可夫链", "number": 60, "level": 1},
    {"text": "4.1 马尔可夫过程", "number": 60, "level": 2},
    {"text": "4.2 马尔可夫链及其转移概率", "number": 70, "level": 2},
    {"text": "4.3 马尔可夫链的分布", "number": 70, "level": 2},
    {"text": "4.4 遍历性与平稳分布", "number": 79, "level": 2},
    {"text": "4.5 状态的分类与周期", "number": 86, "level": 2},
    {"text": "4.6 状态空间的分解", "number": 94, "level": 2},
    {"text": "习题四", "number": 95, "level": 2},

    # 第五章 平稳随机过程 .......... 101
    {"text": "第五章 平稳随机过程", "number": 101, "level": 1},
    {"text": "5.1 平稳过程及相关函数", "number": 101, "level": 2},
    {"text": "5.2 均方导数与均方积分", "number": 109, "level": 2},
    {"text": "5.3 各态历经性", "number": 118, "level": 2},
    {"text": "5.4 平稳过程的谱密度", "number": 127, "level": 2},
    {"text": "5.5 联合平稳过程", "number": 142, "level": 2},
    {"text": "5.6 线性时不变系统", "number": 148, "level": 2},
    {"text": "习题五", "number": 157, "level": 2},

    # 第六章 时间序列分析 .......... 162
    {"text": "第六章 时间序列分析", "number": 162, "level": 1},
    {"text": "6.1 平稳时间序列分析及其应用", "number": 162, "level": 2},
    {"text": "6.2 平稳时间序列及其线性模型", "number": 165, "level": 2},
    {"text": "6.3 平稳性和平稳性", "number": 177, "level": 2},
    {"text": "6.4 (自)相关系数与偏(自)相关函数、线性模型的性质", "number": 189, "level": 2},
    {"text": "6.5 非平稳时间序列", "number": 205, "level": 2},
    {"text": "6.6 平稳时间序列线性模型的参数估计", "number": 216, "level": 2},
    {"text": "6.7 ARCH 模型和 GARCH 模型介绍", "number": 223, "level": 2},
    {"text": "习题六", "number": 230, "level": 2},

    {"text": "部分习题参考答案", "number": 233, "level": 1},
    {"text": "参考文献", "number": 242, "level": 1},
]


def printed_to_physical(printed_page: int) -> int:
    """印刷页 → PDF 物理页（0-based）"""
    return CONTENT_START_PAGE + printed_page - 2  # 0-based: 第一章 = 印刷 1 = 物理 9


def build_outline(items, pdf):
    """把 TOC 列表写入 PDF 的 /Outlines。"""
    # 移除旧 /Outlines
    if '/Outlines' in pdf.Root:
        del pdf.Root.Outlines

    # 顶层容器
    with pdf.open_outline() as outline:
        # 先构造所有 pikepdf OutlineItem，按层级挂到 children
        # 简单策略：维护 current_l1, current_l2 指针
        cur_l1 = None
        cur_l2 = None
        bookmarks = []
        for item in items:
            phys = printed_to_physical(item["number"])
            if phys < 0 or phys >= len(pdf.pages):
                print(f"  [跳过] {item['text']}: 印刷页 {item['number']} → 物理页 {phys+1} 越界")
                continue
            bm = pikepdf.OutlineItem(item["text"], phys, 'Fit')
            lvl = item["level"]
            if lvl == 1:
                cur_l1 = bm
                cur_l1.children = []
                bookmarks.append(cur_l1)
                cur_l2 = None
            elif lvl == 2:
                if cur_l1 is None:
                    bookmarks.append(bm)
                    cur_l1 = bm
                    cur_l1.children = []
                else:
                    cur_l1.children.append(bm)
                cur_l2 = bm
                cur_l2.children = []
            else:
                # 不应有更深层级
                if cur_l2 is not None:
                    cur_l2.children.append(bm)
                elif cur_l1 is not None:
                    cur_l1.children.append(bm)
                else:
                    bookmarks.append(bm)
        outline.root.extend(bookmarks)


def main():
    if not SRC.exists():
        print(f"找不到源文件: {SRC}")
        return
    print(f"打开: {SRC}")
    with pikepdf.Pdf.open(SRC) as pdf:
        print(f"  共 {len(pdf.pages)} 页")
        # 写入元数据
        with pdf.open_metadata() as meta:
            meta['xmp:CreatorTool'] = 'autoContents (manual outline rebuild)'
            meta['pdf:Producer'] = 'autoContents'
            meta['xmp:CreateDate'] = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        pdf.docinfo = pdf.make_indirect(pikepdf.Dictionary({
            '/Creator': 'autoContents',
            '/Producer': 'autoContents',
            '/CreationDate': datetime.now().strftime("D:%Y%m%d%H%M%S"),
            '/URL': 'https://github.com/NatsUijm/autoContents',
            '/Comments': '本 PDF 书签由 autoContents 程序生成（手动重建目录页范围），感谢您使用本程序！',
        }))

        # 写入新 outline
        build_outline(TOC, pdf)

        # 在最前面加一个"目录"项（指向 toc_start 物理页）
        with pdf.open_outline() as outline:
            toc_bm = pikepdf.OutlineItem('目录', TOC_START_PAGE - 1, 'Fit')
            # 让它成为第一个顶级条目
            existing = list(outline.root)
            outline.root.clear()
            outline.root.append(toc_bm)
            for b in existing:
                outline.root.append(b)

        pdf.save(DST)
    print(f"已生成: {DST}")
    print(f"大小: {DST.stat().st_size:,} bytes")


if __name__ == '__main__':
    main()