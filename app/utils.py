import os
import io
import fitz  # PyMuPDF
from PIL import Image
from bs4 import BeautifulSoup
from reportlab.pdfgen import canvas
from PyPDF2 import PdfMerger
from .models import db, SVGElement, LayoutHyperlink

# ========================
# PDF Generator (Full dengan Hyperlink SVG + DB)
# ========================
def generate_planner_pdf(config, output_path):
    product_id = config['product_id']
    orientation = config['orientation']
    ring = config['ring']
    tab = config['tab']
    weekly = config['weekly_layout']
    daily = config['daily_layout']
    start_day = config['start_day']

    base_path = f"static/assets/{product_id}/{orientation}"
    os.makedirs("temp", exist_ok=True)
    temp_pages = []

    def image_to_pdf(image_path, temp_name, layout_type=None, option_name=None):
        image = Image.open(image_path).convert('RGB')
        img_width, img_height = image.size

        packet = io.BytesIO()
        c = canvas.Canvas(packet, pagesize=(img_width, img_height))
        c.drawImage(image_path, 0, 0, width=img_width, height=img_height)

        # Tambahkan hyperlink dari SVGElement jika ada
        if layout_type and option_name:
            coords = SVGElement.query.filter_by(
                product_id=product_id,
                layout_type=layout_type,
                option_name=option_name
            ).all()
            for el in coords:
                c.linkRect(
                    "", el.name,
                    (el.x, el.y, el.x + 50, el.y + 20),
                    relative=0
                )

        c.save()
        temp_path = f"temp/{temp_name}.pdf"
        with open(temp_path, 'wb') as f:
            f.write(packet.getvalue())
        temp_pages.append(temp_path)

    # ===== Tambah Halaman ====
    if orientation == "landscape" and ring:
        ring_path = os.path.join(base_path, "rings", f"{ring}.png")
        if os.path.exists(ring_path):
            image_to_pdf(ring_path, f"{product_id}_ring")

    tab_path = os.path.join(base_path, "tabs", f"{tab}.png")
    if os.path.exists(tab_path):
        image_to_pdf(tab_path, f"{product_id}_tab")

    weekly_path = os.path.join(base_path, "layouts", f"weekly_{weekly}.png")
    if os.path.exists(weekly_path):
        image_to_pdf(weekly_path, f"{product_id}_weekly", layout_type='weekly', option_name=weekly)

    if daily and daily != 'none':
        daily_path = os.path.join(base_path, "layouts", f"daily_{daily}.png")
        if os.path.exists(daily_path):
            image_to_pdf(daily_path, f"{product_id}_daily", layout_type='daily', option_name=daily)

    for extra in ['cover', 'icons', 'stickers']:
        extra_path = os.path.join(base_path, extra, f"{extra}.png")
        if os.path.exists(extra_path):
            image_to_pdf(extra_path, f"{product_id}_{extra}")

    # ===== Gabungkan Semua Halaman ====
    merged_path = f"temp/merged_{product_id}.pdf"
    merger = PdfMerger()
    for pdf in temp_pages:
        merger.append(pdf)
    merger.write(merged_path)
    merger.close()

    # ===== Tambahkan Hyperlink dari DB LayoutHyperlink ====
    doc = fitz.open(merged_path)
    hyperlinks = LayoutHyperlink.query.filter_by(layout_type='weekly', layout_name=weekly).all()

    for link in hyperlinks:
        if link.page and link.page <= len(doc):
            page = doc[link.page - 1]
            rect = fitz.Rect(link.x, link.y, link.x + link.width, link.y + link.height)
            if link.destination and link.destination.startswith("page:"):
                try:
                    dest_page = int(link.destination.split(":")[1]) - 1
                    page.insert_link({
                        "kind": fitz.LINK_GOTO,
                        "from": rect,
                        "page": dest_page
                    })
                except:
                    continue
            elif link.destination:
                page.insert_link({
                    "kind": fitz.LINK_URI,
                    "from": rect,
                    "uri": link.destination
                })

    doc.save(output_path)
    doc.close()

    # ===== Cleanup sementara =====
    os.remove(merged_path)
    for f in temp_pages:
        os.remove(f)

# ========================
# SVG Coordinate Extractor
# ========================
def parse_svg(filepath):
    with open(filepath, 'r', encoding='utf-8') as f:
        svg = f.read()
    soup = BeautifulSoup(svg, 'xml')
    elements = []

    for text in soup.find_all('text'):
        name = text.string.strip() if text.string else 'unnamed'
        x = float(text.get('x', 0))
        y = float(text.get('y', 0))
        elements.append({'name': name, 'x': x, 'y': y})

    return elements

def save_svg_coordinates(product_id, layout_type, option_name, svg_path):
    coords = parse_svg(svg_path)
    for el in coords:
        db.session.add(SVGElement(
            product_id=product_id,
            layout_type=layout_type,
            option_name=option_name,
            name=el['name'],
            x=el['x'],
            y=el['y']
        ))
    db.session.commit()

# ========================
# PDF Hyperlink Extractor
# ========================
def extract_pdf_links(pdf_path):
    doc = fitz.open(pdf_path)
    results = []

    for page_num in range(len(doc)):
        page = doc[page_num]
        links = page.get_links()
        for link in links:
            if 'from' in link and 'uri' not in link:
                rect = link['from']
                destination = link.get('page')
                dest_str = f"page:{destination + 1}" if isinstance(destination, int) else ''
                results.append({
                    'page': page_num + 1,
                    'x': rect.x0,
                    'y': rect.y0,
                    'width': rect.width,
                    'height': rect.height,
                    'destination': dest_str
                })

    doc.close()
    return results

# ========================
# Extract Product ID dari Kode Akses
# ========================
def get_product_id_from_code(code):
    try:
        return int(code.split('-')[0])
    except (IndexError, ValueError):
        return None
