import posixpath
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import pypdfium2 as pdfium
from defusedxml.ElementTree import fromstring
from PIL import Image

from app.config import Settings
from app.documents.validation import OFFICE_PARTS, ProcessingError, text_decode


@dataclass
class Section:
    title: str
    text: str
    kind: str = "DOCUMENT"
    page: int | None = None


def ocr_image(image: Image.Image, settings: Settings) -> str:
    command = shutil.which("tesseract")
    if command is None:
        raise ProcessingError("OCR_UNAVAILABLE", "OCR 引擎不可用，请检查 Worker 安装")
    if image.width * image.height > 20_000_000:
        raise ProcessingError("IMAGE_LIMIT", "OCR 图片像素超过限制")
    with TemporaryDirectory(prefix="campus-ocr-") as folder:
        source = Path(folder) / "page.png"
        image.convert("RGB").save(source)
        try:
            result = subprocess.run(
                [command, str(source), "stdout", "-l", settings.ocr_languages],
                capture_output=True,
                timeout=settings.ocr_timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ProcessingError("OCR_TIMEOUT", "单页 OCR 超时") from None
        if result.returncode:
            raise ProcessingError("OCR_FAILED", "OCR 失败，请检查语言包与图片")
        return result.stdout.decode("utf-8", errors="replace").strip()


def xml_text(data: bytes, tag: str) -> str:
    root = fromstring(data)
    return "\n".join((el.text or "") for el in root.iter() if el.tag.endswith(tag))


def ordered_parts(archive: ZipFile, main: str, tag: str, prefix: str) -> list[tuple[str, str]]:
    """Use package relationships so pages and worksheet labels follow actual document order."""
    rels = posixpath.join(posixpath.dirname(main), "_rels", posixpath.basename(main) + ".rels")
    if rels not in archive.namelist():
        raise ProcessingError("INVALID_OFFICE", "Office 文档缺少章节关系")
    targets = {}
    for rel in fromstring(archive.read(rels)):
        if rel.attrib.get("TargetMode") == "External":
            continue
        target = rel.attrib.get("Target", "")
        path = posixpath.normpath(
            target.lstrip("/")
            if target.startswith("/")
            else posixpath.join(posixpath.dirname(main), target)
        )
        if path.startswith(prefix) and path.endswith(".xml") and path in archive.namelist():
            targets[rel.attrib.get("Id")] = path
    result = []
    for element in fromstring(archive.read(main)).iter():
        if not element.tag.endswith("}" + tag):
            continue
        relation = next((v for k, v in element.attrib.items() if k.endswith("}id")), None)
        if relation not in targets:
            raise ProcessingError("INVALID_OFFICE", "Office 章节关系无效")
        result.append((targets[relation], element.attrib.get("name", "")))
    return result


def parse_file(
    path: Path, kind: str, settings: Settings, on_ocr: Callable[[], None]
) -> list[Section]:
    sections: list[Section] = []
    if kind == "pdf":
        try:
            with pdfium.PdfDocument(str(path)) as pdf:
                if not 0 < len(pdf) <= settings.parsing_max_pages:
                    raise ProcessingError("PAGE_LIMIT", "PDF 页数超过限制或没有页面")
                for index in range(len(pdf)):
                    page = pdf[index]
                    text_page = page.get_textpage()
                    value = text_page.get_text_range().strip()
                    text_page.close()
                    if not value:
                        on_ocr()
                        width, height = page.get_size()
                        if width * height * 4 > 20_000_000:
                            raise ProcessingError("IMAGE_LIMIT", "PDF 页面尺寸过大，无法 OCR")
                        bitmap = page.render(scale=2)
                        image = bitmap.to_pil()
                        value = ocr_image(image, settings)
                        image.close()
                        bitmap.close()
                    sections.append(Section(f"第 {index + 1} 页", value, "PAGE", index + 1))
                    page.close()
                    enforce_size(sections, settings)
        except ProcessingError:
            raise
        except Exception:
            raise ProcessingError("INVALID_PDF", "PDF 无法解析，可能已损坏或受密码保护") from None
    elif kind in OFFICE_PARTS:
        with ZipFile(path) as archive:
            if kind == "docx":
                root = fromstring(archive.read("word/document.xml"))
                value = "\n".join(
                    "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t"))
                    for p in root.iter()
                    if p.tag.endswith("}p")
                )
                sections.append(Section("正文", value))
            elif kind == "pptx":
                slides = ordered_parts(archive, "ppt/presentation.xml", "sldId", "ppt/slides/")
                if len(slides) > settings.parsing_max_pages:
                    raise ProcessingError("PAGE_LIMIT", "幻灯片数量超过限制")
                for index, (name, _) in enumerate(slides):
                    value = xml_text(archive.read(name), "}t")
                    if not value.strip():
                        # Only internal slide image relationships; never fetch remote URLs.
                        rel = f"ppt/slides/_rels/{Path(name).name}.rels"
                        images: list[str] = []
                        if rel in archive.namelist():
                            for r in fromstring(archive.read(rel)):
                                target = r.attrib.get("Target", "")
                                if r.attrib.get("TargetMode") != "External" and target.startswith(
                                    "../media/"
                                ):
                                    images.append("ppt/media/" + Path(target).name)
                        value = office_ocr(archive, images, settings, on_ocr)
                    sections.append(Section(f"幻灯片 {index + 1}", value, "SLIDE", index + 1))
            else:
                shared = []
                if "xl/sharedStrings.xml" in archive.namelist():
                    root = fromstring(archive.read("xl/sharedStrings.xml"))
                    shared = [
                        "".join(t.text or "" for t in si.iter() if t.tag.endswith("}t"))
                        for si in root
                    ]
                sheets = ordered_parts(archive, "xl/workbook.xml", "sheet", "xl/worksheets/")
                if len(sheets) > 100:
                    raise ProcessingError("SHEET_LIMIT", "工作表数量超过限制")
                cells = 0
                for index, (name, label) in enumerate(sheets):
                    lines: list[str] = []
                    for row in fromstring(archive.read(name)).iter():
                        if not row.tag.endswith("}row"):
                            continue
                        values: list[str] = []
                        for cell in row:
                            cells += 1
                            if cells > 100_000:
                                raise ProcessingError("CELL_LIMIT", "工作表单元格数量超过限制")
                            v = next((el.text or "" for el in cell if el.tag.endswith("}v")), "")
                            if cell.attrib.get("t") == "s":
                                v = shared[int(v)] if v.isdigit() and int(v) < len(shared) else ""
                            elif cell.attrib.get("t") == "inlineStr":
                                v = "".join(
                                    el.text or "" for el in cell.iter() if el.tag.endswith("}t")
                                )
                            values.append(v)
                        lines.append("\t".join(values))
                    sections.append(
                        Section(
                            label[:200] or f"工作表 {index + 1}",
                            "\n".join(lines),
                            "SHEET",
                        )
                    )
                    enforce_size(sections, settings)
            if not any(s.text.strip() for s in sections):
                media = [n for n in archive.namelist() if "/media/" in n]
                value = office_ocr(archive, media, settings, on_ocr)
                if value:
                    sections = [Section("图片识别", value)]
    elif kind in {"txt", "md", "markdown"}:
        sections = [Section("正文", text_decode(path.read_bytes()))]
    else:
        on_ocr()
        with Image.open(path) as image:
            frames = getattr(image, "n_frames", 1) if kind in {"tif", "tiff"} else 1
            if frames > settings.parsing_max_pages:
                raise ProcessingError("PAGE_LIMIT", "图片帧数量超过限制")
            for index in range(frames):
                image.seek(index)
                sections.append(
                    Section(f"图片 {index + 1}", ocr_image(image, settings), "IMAGE", index + 1)
                )
    enforce_size(sections, settings)
    if not any(section.text.strip() for section in sections):
        raise ProcessingError("EMPTY_TEXT", "未提取到有效文本，请检查文件或 OCR 配置")
    for section in sections:
        section.text = section.text.replace("\r\n", "\n").replace("\x00", "").strip()
    return sections


def office_ocr(
    archive: ZipFile, names: list[str], settings: Settings, on_ocr: Callable[[], None]
) -> str:
    if len(names) > 100:
        raise ProcessingError("IMAGE_LIMIT", "Office OCR 图片数量超过限制")
    texts = []
    for name in names:
        if Path(name).suffix.lower() not in {
            ".png",
            ".jpg",
            ".jpeg",
            ".tif",
            ".tiff",
            ".bmp",
            ".webp",
        }:
            continue
        on_ocr()
        with Image.open(BytesIO(archive.read(name))) as image:
            texts.append(ocr_image(image, settings))
    return "\n".join(texts)


def enforce_size(sections: list[Section], settings: Settings) -> None:
    if (
        len(sections) > settings.parsing_max_pages
        or sum(len(s.text) for s in sections) > settings.parsing_max_chars
    ):
        raise ProcessingError("TEXT_LIMIT", "提取文本或章节数量超过限制")


def chunks(value: str, size: int = 1200, overlap: int = 150) -> list[tuple[int, int, str]]:
    result = []
    start = 0
    while start < len(value):
        end = min(start + size, len(value))
        if value[start:end].strip():
            result.append((start, end, value[start:end]))
        if end == len(value):
            break
        start = end - overlap
    return result
