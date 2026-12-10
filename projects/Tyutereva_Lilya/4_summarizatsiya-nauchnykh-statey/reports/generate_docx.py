import base64
import html
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

PROJECT_NUM = 4
EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def render_mermaid_png(mermaid_code: str, project_dir: str) -> str:
    """Р РµРЅРґРµСЂРёС‚ Mermaid C4-РґРёР°РіСЂР°РјРјСѓ РІ PNG С‡РµСЂРµР· mermaid.ink Рё СЃРѕС…СЂР°РЅСЏРµС‚ РІ reports/figures/c4_diagram.png."""
    fig_dir = os.path.join(project_dir, "reports", "figures")
    os.makedirs(fig_dir, exist_ok=True)
    out_png = os.path.join(fig_dir, "c4_diagram.png")
    b64 = base64.urlsafe_b64encode(mermaid_code.strip().encode("utf-8")).decode("ascii")
    url = f"https://mermaid.ink/img/{b64}?type=png&bgColor=white"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read()
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            with open(out_png, "wb") as f:
                f.write(data)
            return out_png
    except Exception:
        pass
    return out_png if os.path.exists(out_png) else ""


def _shade_cell(cell, hex_color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def _strip_md_inline(text: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"`(.+?)`", r"\1", text)
    return text.strip()


def _md_inline_to_html(text: str) -> str:
    esc = html.escape(text)
    esc = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc)
    esc = re.sub(r"`(.+?)`", r"<code>\1</code>", esc)
    return esc


def build_docx(md_text: str, project_dir: str, out_docx: str) -> None:
    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Inches(0.75)
        sec.bottom_margin = Inches(0.75)
        sec.left_margin = Inches(0.8)
        sec.right_margin = Inches(0.8)

    lines = md_text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped or stripped == "---":
            i += 1
            continue

        # Code block
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if lang == "mermaid":
                png_path = render_mermaid_png("\n".join(code_lines), project_dir)
                if png_path and os.path.exists(png_path):
                    p_img = doc.add_paragraph()
                    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p_img.add_run().add_picture(png_path, width=Inches(5.8))
                    p_cap = doc.add_paragraph()
                    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    r_cap = p_cap.add_run("C4 Р”РёР°РіСЂР°РјРјР° РєРѕРЅС‚РµР№РЅРµСЂРѕРІ")
                    r_cap.italic = True
                    r_cap.font.size = Pt(9)
                else:
                    p = doc.add_paragraph()
                    run = p.add_run("\n".join(code_lines))
                    run.font.name = "Consolas"
                    run.font.size = Pt(8.5)
            else:
                p = doc.add_paragraph()
                run = p.add_run("\n".join(code_lines))
                run.font.name = "Consolas"
                run.font.size = Pt(8.5)
            i += 1
            continue

        # Image
        img_m = re.match(r"^!\[(.*?)\]\((.+?)\)$", stripped)
        if img_m:
            caption, rel_path = img_m.group(1), img_m.group(2)
            abs_img = os.path.join(project_dir, rel_path.replace("/", os.sep))
            if os.path.exists(abs_img):
                p_img = doc.add_paragraph()
                p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_img.add_run().add_picture(abs_img, width=Inches(5.8))
                p_cap = doc.add_paragraph()
                p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                r_cap = p_cap.add_run(caption)
                r_cap.italic = True
                r_cap.font.size = Pt(9)
            i += 1
            continue

        # Table
        if stripped.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:\-\|]+\|$", lines[i + 1].strip()):
            tbl_lines = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                tbl_lines.append(lines[i].strip())
                i += 1
            rows_raw = [
                [c.strip() for c in row.strip("|").split("|")]
                for idx_r, row in enumerate(tbl_lines)
                if idx_r != 1
            ]
            if rows_raw:
                tbl = doc.add_table(rows=len(rows_raw), cols=len(rows_raw[0]))
                tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
                for r_idx, row_vals in enumerate(rows_raw):
                    cells = tbl.rows[r_idx].cells
                    for c_idx, val in enumerate(row_vals[: len(cells)]):
                        cells[c_idx].text = _strip_md_inline(val)
                        if r_idx == 0:
                            _shade_cell(cells[c_idx], "D9E1F2")
                            for p_c in cells[c_idx].paragraphs:
                                for run in p_c.runs:
                                    run.bold = True
                                    run.font.size = Pt(9.5)
                        else:
                            for p_c in cells[c_idx].paragraphs:
                                for run in p_c.runs:
                                    run.font.size = Pt(9.0)
            continue

        # Headings
        if stripped.startswith("# "):
            h = doc.add_heading(_strip_md_inline(stripped[2:]), level=0)
            h.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif stripped.startswith("## "):
            doc.add_heading(_strip_md_inline(stripped[3:]), level=1)
        elif stripped.startswith("### "):
            doc.add_heading(_strip_md_inline(stripped[4:]), level=2)
        elif re.match(r"^[-*]\s+", stripped):
            p = doc.add_paragraph(style="List Bullet")
            p.add_run(_strip_md_inline(re.sub(r"^[-*]\s+", "", stripped)))
        elif re.match(r"^\d+\.\s+", stripped):
            p = doc.add_paragraph(style="List Number")
            p.add_run(_strip_md_inline(re.sub(r"^\d+\.\s+", "", stripped)))
        else:
            doc.add_paragraph(_strip_md_inline(stripped))
        i += 1

    doc.save(out_docx)


def build_pdf(md_text: str, project_dir: str, out_pdf: str) -> None:
    edge = next((p for p in EDGE_PATHS if os.path.exists(p)), None)
    if not edge:
        raise RuntimeError("Microsoft Edge executable not found for PDF export")

    html_parts = []
    lines = md_text.splitlines()
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if not stripped:
            i += 1
            continue
        if stripped == "---":
            html_parts.append("<hr/>")
            i += 1
            continue
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            code_text = html.escape("\n".join(code_lines))
            if lang == "mermaid":
                png_path = render_mermaid_png("\n".join(code_lines), project_dir)
                if png_path and os.path.exists(png_path):
                    with open(png_path, "rb") as f_img:
                        b64 = base64.b64encode(f_img.read()).decode("ascii")
                    html_parts.append(
                        f'<figure><img src="data:image/png;base64,{b64}" alt="C4 Р”РёР°РіСЂР°РјРјР° РєРѕРЅС‚РµР№РЅРµСЂРѕРІ" style="max-height:460px;"/>'
                        f'<figcaption>C4 Р”РёР°РіСЂР°РјРјР° РєРѕРЅС‚РµР№РЅРµСЂРѕРІ</figcaption></figure>'
                    )
                else:
                    html_parts.append(f'<div class="diagram-box"><div class="diagram-title">C4 РђСЂС…РёС‚РµРєС‚СѓСЂРЅР°СЏ СЃС…РµРјР° (Mermaid)</div><pre>{code_text}</pre></div>')
            else:
                html_parts.append(f"<pre><code>{code_text}</code></pre>")
            i += 1
            continue
        img_m = re.match(r"^!\[(.*?)\]\((.+?)\)$", stripped)
        if img_m:
            cap, rel = img_m.group(1), img_m.group(2)
            abs_img = os.path.join(project_dir, rel.replace("/", os.sep))
            if os.path.exists(abs_img):
                ext = os.path.splitext(abs_img)[1].lower().lstrip(".") or "png"
                if ext == "jpg":
                    ext = "jpeg"
                with open(abs_img, "rb") as f_img:
                    b64 = base64.b64encode(f_img.read()).decode("ascii")
                html_parts.append(
                    f'<figure><img src="data:image/{ext};base64,{b64}" alt="{html.escape(cap)}"/>'
                    f'<figcaption>{html.escape(cap)}</figcaption></figure>'
                )
            i += 1
            continue
        if stripped.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:\-\|]+\|$", lines[i + 1].strip()):
            tbl_lines = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                tbl_lines.append(lines[i].strip())
                i += 1
            rows_raw = [[c.strip() for c in row.strip("|").split("|")] for idx_r, row in enumerate(tbl_lines) if idx_r != 1]
            if rows_raw:
                t_html = ["<table><thead><tr>"]
                for h_cell in rows_raw[0]:
                    t_html.append(f"<th>{_md_inline_to_html(h_cell)}</th>")
                t_html.append("</tr></thead><tbody>")
                for row_vals in rows_raw[1:]:
                    t_html.append("<tr>" + "".join(f"<td>{_md_inline_to_html(v)}</td>" for v in row_vals) + "</tr>")
                t_html.append("</tbody></table>")
                html_parts.append("".join(t_html))
            continue
        if stripped.startswith("# "):
            html_parts.append(f"<h1>{_md_inline_to_html(stripped[2:])}</h1>")
        elif stripped.startswith("## "):
            html_parts.append(f"<h2>{_md_inline_to_html(stripped[3:])}</h2>")
        elif stripped.startswith("### "):
            html_parts.append(f"<h3>{_md_inline_to_html(stripped[4:])}</h3>")
        elif re.match(r"^[-*]\s+", stripped):
            items = []
            while i < len(lines) and re.match(r"^[-*]\s+", lines[i].strip()):
                items.append(f"<li>{_md_inline_to_html(re.sub(r'^[-*]\\s+', '', lines[i].strip()))}</li>")
                i += 1
            html_parts.append("<ul>" + "".join(items) + "</ul>")
            continue
        elif re.match(r"^\d+\.\s+", stripped):
            items = []
            while i < len(lines) and re.match(r"^\d+\.\s+", lines[i].strip()):
                items.append(f"<li>{_md_inline_to_html(re.sub(r'^\\d+\\.\\s+', '', lines[i].strip()))}</li>")
                i += 1
            html_parts.append("<ol>" + "".join(items) + "</ol>")
            continue
        else:
            html_parts.append(f"<p>{_md_inline_to_html(stripped)}</p>")
        i += 1

    full_html = f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8"/>
<style>
  @page {{ size: A4; margin: 16mm 15mm; }}
  body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #1a202c; font-size: 10.5pt; line-height: 1.48; }}
  h1 {{ color: #1f4e78; font-size: 18pt; border-bottom: 2px solid #1f4e78; padding-bottom: 6px; margin-top: 0; }}
  h2 {{ color: #1f4e78; font-size: 13.5pt; margin-top: 18px; border-bottom: 1px solid #cbd5e0; padding-bottom: 3px; }}
  h3 {{ color: #2d3748; font-size: 11.5pt; margin-top: 12px; }}
  table {{ border-collapse: collapse; width: 100%; margin: 10px 0; font-size: 9.2pt; page-break-inside: avoid; }}
  th, td {{ border: 1px solid #cbd5e0; padding: 6px 8px; text-align: left; }}
  th {{ background-color: #d9e1f2; font-weight: 700; }}
  tr:nth-child(even) td {{ background-color: #f8fafc; }}
  pre {{ background: #f1f5f9; border: 1px solid #cbd5e0; border-radius: 5px; padding: 8px 10px; font-family: Consolas, monospace; font-size: 8.5pt; white-space: pre-wrap; page-break-inside: avoid; }}
  code {{ background: #edf2f7; padding: 1px 4px; border-radius: 3px; font-family: Consolas, monospace; font-size: 9pt; }}
  pre code {{ background: transparent; padding: 0; }}
  .diagram-box {{ border: 1px solid #90cdf4; background: #ebf8ff; border-radius: 6px; padding: 8px; margin: 10px 0; page-break-inside: avoid; }}
  .diagram-title {{ font-weight: 700; color: #2b6cb0; margin-bottom: 4px; font-size: 9.5pt; }}
  figure {{ text-align: center; margin: 12px 0; page-break-inside: avoid; }}
  figure img {{ max-width: 94%; max-height: 310px; border: 1px solid #cbd5e0; border-radius: 4px; }}
  figcaption {{ font-size: 9pt; color: #4a5568; font-style: italic; margin-top: 4px; }}
  hr {{ border: none; border-top: 1px solid #e2e8f0; margin: 12px 0; }}
</style>
</head>
<body>
{"".join(html_parts)}
</body>
</html>"""

    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tmp:
        tmp.write(full_html)
        tmp_html = tmp.name

    try:
        subprocess.run(
            [edge, "--headless", "--disable-gpu", "--no-sandbox", f"--print-to-pdf={out_pdf}", tmp_html],
            check=True,
            capture_output=True,
        )
    finally:
        if os.path.exists(tmp_html):
            os.remove(tmp_html)


def generate_report() -> None:
    reports_dir = os.path.dirname(os.path.abspath(__file__))
    project_dir = os.path.dirname(reports_dir)
    root_md = os.path.join(project_dir, "REPORT.md")
    rep_md = os.path.join(reports_dir, f"REPORT_PROJECT_{PROJECT_NUM}.md")
    out_docx = os.path.join(reports_dir, f"REPORT_PROJECT_{PROJECT_NUM}.docx")
    out_pdf = os.path.join(project_dir, "REPORT.pdf")

    shutil.copyfile(root_md, rep_md)
    with open(root_md, "r", encoding="utf-8") as f:
        md_text = f.read()

    build_docx(md_text, project_dir, out_docx)
    build_pdf(md_text, project_dir, out_pdf)
    print(f"Generated {out_docx} and {out_pdf}")


if __name__ == "__main__":
    generate_report()

