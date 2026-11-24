# -*- coding: utf-8 -*-
"""生成 testdata/docs 下的解析器固定样本（pdf / docx / xlsx / pptx，P1-1 验收）。

只在更新样本时手动运行（依赖已装进 sidecar/.venv）：
    cd testdata && ../sidecar/.venv/Scripts/python make-fixtures.py

PDF 为纯标准库手写的最小合法 PDF（Helvetica、仅 ASCII、两页），
避免为测试样本引入额外依赖；其余格式用产品同款解析库生成，保证"真实"。
"""

from __future__ import annotations

import pathlib
import sys

HERE = pathlib.Path(__file__).parent
DOCS = HERE / "docs"


def make_pdf(path: pathlib.Path) -> None:
    """两页 ASCII PDF：对象 1 目录 / 2 页树 / 3 字体 / 4-5 页1 / 6-7 页2。"""

    def content(lines: list[str]) -> bytes:
        parts = [b"BT /F1 12 Tf 72 720 Td 16 TL"]
        for line in lines:
            escaped = line.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
            parts.append(b"(" + escaped.encode("ascii") + b") Tj T*")
        parts.append(b"ET")
        return b"\n".join(parts)

    def page(num: int, contents: int) -> bytes:
        return (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Contents {contents} 0 R /Resources << /Font << /F1 3 0 R >> >> >>".encode()
        )

    p1 = ["Sample Purchase Contract", "Document No. DM-2026-001",
          "This specification defines the delivery and acceptance rules."]
    p2 = ["Penalty clause: 0.5 percent of the total contract amount per day of delay.",
          "More than 30 days of delay entitles the buyer to terminate the contract."]

    bodies = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [4 0 R 6 0 R] /Count 2 >>",
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        4: page(4, 5),
        5: b"<< /Length " + str(len(content(p1))).encode() + b" >>\nstream\n" + content(p1) + b"\nendstream",
        6: page(6, 7),
        7: b"<< /Length " + str(len(content(p2))).encode() + b" >>\nstream\n" + content(p2) + b"\nendstream",
    }

    out = bytearray(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}
    for num in sorted(bodies):
        offsets[num] = len(out)
        out += f"{num} 0 obj\n".encode() + bodies[num] + b"\nendobj\n"

    xref_at = len(out)
    count = max(bodies) + 1
    out += f"xref\n0 {count}\n".encode()
    out += b"0000000000 65535 f \n"
    for num in range(1, count):
        out += f"{offsets[num]:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {count} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))


def make_cn_pdf(path: pathlib.Path) -> None:
    """单页中文 PDF（S-8）：非嵌入 Identity-H CIDFontType2 + ToUnicode CMap。

    关键设计：CID = Unicode 码位 + 0x1000（**非恒等映射**），提取器必须真正解析
    bfchar CMap 才能得到正确文本——正好验证 S-8 关心的 ToUnicode 提取路径。
    字体不嵌入（提取只依赖 ToUnicode，不需要字形），纯标准库实现，零新增依赖。
    """
    lines = [
        "采购合同(中文样本)",
        "合同编号:DM-2026-001",
        "第三条 违约责任:违约金按合同总额的 0.5%/日 计算。",
    ]
    # 注意：正文只能用 ASCII 标点——全角标点在 U+FF00 区段，+0x1000 后
    # CID 超出 4 位十六进制码位空间（codespace 上限 FFFF），CMap 会失效。
    text = "".join(lines)
    cid_offset = 0x1000

    def cid_hex(ch: str) -> str:
        return f"{ord(ch) + cid_offset:04X}"

    def uni_hex(ch: str) -> str:
        return f"{ord(ch):04X}"

    # 内容流：每行一个 <CID 串> Tj
    content_parts = [b"BT /F1 12 Tf 72 720 Td 18 TL"]
    for line in lines:
        hexstr = "".join(cid_hex(ch) for ch in line)
        content_parts.append(f"<{hexstr}> Tj T*".encode("ascii"))
    content_parts.append(b"ET")
    content = b"\n".join(content_parts)

    # ToUnicode CMap：bfchar 把 CID 映射回 Unicode（每块最多 100 条）
    unique = sorted(set(text))
    bf_entries = [f"<{cid_hex(ch)}> <{uni_hex(ch)}>" for ch in unique]
    cmap_lines = [
        "/CIDInit /ProcSet findresource begin",
        "12 dict begin",
        "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def",
        "/CMapType 2 def",
        "1 begincodespacerange",
        "<0000> <FFFF>",
        "endcodespacerange",
    ]
    for i in range(0, len(bf_entries), 100):
        chunk = bf_entries[i : i + 100]
        cmap_lines.append(f"{len(chunk)} beginbfchar")
        cmap_lines.extend(chunk)
        cmap_lines.append("endbfchar")
    cmap_lines += [
        "endcmap",
        "CMapName currentdict /CMap defineresource pop",
        "end",
        "end",
    ]
    cmap = ("\n".join(cmap_lines) + "\n").encode("ascii")

    def stream(body: bytes) -> bytes:
        return b"<< /Length " + str(len(body)).encode() + b" >>\nstream\n" + body + b"\nendstream"

    bodies = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        4: stream(content),
        5: b"<< /Type /Font /Subtype /Type0 /BaseFont /SimHei /Encoding /Identity-H "
        b"/DescendantFonts [6 0 R] /ToUnicode 7 0 R >>",
        6: b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /SimHei "
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
        b"/FontDescriptor 8 0 R /DW 1000 /CIDToGIDMap /Identity >>",
        7: stream(cmap),
        8: b"<< /Type /FontDescriptor /FontName /SimHei /Flags 4 "
        b"/FontBBox [0 -200 1000 900] /ItalicAngle 0 /Ascent 900 /Descent -200 "
        b"/CapHeight 700 /StemV 80 >>",
    }

    out = bytearray(b"%PDF-1.7\n")
    offsets: dict[int, int] = {}
    for num in sorted(bodies):
        offsets[num] = len(out)
        out += f"{num} 0 obj\n".encode() + bodies[num] + b"\nendobj\n"

    xref_at = len(out)
    count = max(bodies) + 1
    out += f"xref\n0 {count}\n".encode()
    out += b"0000000000 65535 f \n"
    for num in range(1, count):
        out += f"{offsets[num]:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {count} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))


def make_docx(path: pathlib.Path) -> None:
    import docx

    document = docx.Document()
    document.add_heading("采购合同", level=1)
    document.add_heading("第一条 合同标的", level=2)
    document.add_paragraph("甲方向乙方采购示例供应链管理系统的许可与实施服务。")
    document.add_heading("第三条 违约责任", level=2)
    document.add_paragraph("1. 乙方逾期交付的，每逾期一日，违约金按合同总额的 0.5%/日 计算。")
    document.add_paragraph("2. 逾期超过 30 日的，甲方有权单方解除合同，并要求乙方赔偿因此产生的全部损失。")
    document.add_heading("第四条 交付与验收", level=2)
    document.add_paragraph("乙方应于 2026-12-20 前完成交付，交付地点为甲方仓库。")
    document.save(str(path))


def make_xlsx(path: pathlib.Path) -> None:
    import openpyxl

    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "硬件"
    ws1.append(["项目", "数量", "单价", "合计"])
    ws1.append(["服务器", 2, 12000, 24000])
    ws1.append(["交换机", 4, 1500, 6000])
    ws2 = wb.create_sheet("服务")
    ws2.append(["服务项", "人天", "单价"])
    ws2.append(["实施服务", 10, 800])
    ws2.append(["培训", 2, 600])
    wb.save(str(path))


def make_pptx(path: pathlib.Path) -> None:
    from pptx import Presentation

    prs = Presentation()
    slide1 = prs.slides.add_slide(prs.slide_layouts[1])
    slide1.shapes.title.text = "项目月度汇报"
    slide1.placeholders[1].text = "里程碑按计划推进\n联调环境已就绪"
    slide1.notes_slide.notes_text_frame.text = "下周评审测试计划。"
    slide2 = prs.slides.add_slide(prs.slide_layouts[1])
    slide2.shapes.title.text = "风险与应对"
    slide2.placeholders[1].text = "测试环境资源紧张：已申请扩容"
    prs.save(str(path))


def main() -> int:
    DOCS.mkdir(parents=True, exist_ok=True)
    make_pdf(DOCS / "sample-spec.pdf")
    make_cn_pdf(DOCS / "采购合同-中文.pdf")
    make_docx(DOCS / "采购合同.docx")
    make_xlsx(DOCS / "报价单.xlsx")
    make_pptx(DOCS / "项目汇报.pptx")
    print("fixtures written to", DOCS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
