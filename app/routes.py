from flask import Blueprint, render_template, request, redirect, url_for, session, jsonify, flash, send_from_directory
from app.models import AccessCode, DownloadLog
from app.utils import generate_planner_pdf, get_product_id_from_code
from app import db
from datetime import datetime
import os
import fitz  # PyMuPDF

main = Blueprint('main', __name__)

def generate_preview(pdf_path, output_png_path):
    """Generate PNG preview dari halaman pertama PDF."""
    doc = fitz.open(pdf_path)
    page = doc.load_page(0)
    pix = page.get_pixmap(dpi=150)
    pix.save(output_png_path)
    doc.close()

def list_assets_clean(base_path):
    """List semua file gambar di folder tanpa ekstensi."""
    if os.path.exists(base_path):
        return sorted(set(
            os.path.splitext(f)[0]
            for f in os.listdir(base_path)
            if f.lower().endswith(('.png', '.jpg', '.jpeg', '.svg'))
        ))
    return []

def list_layouts_clean(base_path, prefixes):
    """List layout (weekly/daily) dan hapus prefix tertentu."""
    if not os.path.exists(base_path):
        return []
    items = set()
    for f in os.listdir(base_path):
        if not f.lower().endswith(('.png', '.jpg', '.jpeg', '.svg')):
            continue
        fname = os.path.splitext(f)[0]
        for pref in prefixes:
            if fname.lower().startswith(pref.lower()):
                val = fname[len(pref):] if fname.lower().startswith(pref.lower()) else fname
                val = val.lstrip('_-')  # hilangkan _ atau - di awal
                items.add(val)
                break
    return sorted(items)

@main.route('/')
def index():
    return render_template('index.html')

@main.route('/access', methods=['GET', 'POST'])
def access():
    error = None
    if request.method == 'POST':
        kode = request.form.get('code', '').strip()
        access = AccessCode.query.filter_by(code=kode, status='not used').first()

        if access:
            session['access_granted'] = True
            session['access_code'] = kode
            return redirect(url_for('main.builder'))
        else:
            error = "Invalid or already used access code."

    return render_template('access.html', error=error)

@main.route('/builder', methods=['GET'])
def builder():
    if not session.get('access_granted'):
        return redirect(url_for('main.access'))

    access_code = session.get('access_code')
    product_id = get_product_id_from_code(access_code)
    if not product_id:
        flash("Kode akses tidak valid.")
        return redirect(url_for('main.access'))

    session['product_id'] = product_id
    orientation = session.get('orientation', 'portrait')
    asset_base = os.path.join('static', 'assets', str(product_id), orientation)

    rings = list_assets_clean(os.path.join(asset_base, 'rings'))
    tabs = list_assets_clean(os.path.join(asset_base, 'tabs'))
    weekly_layouts = list_layouts_clean(os.path.join(asset_base, 'layouts'), ['weekly_', 'weekly-', 'weekly'])
    daily_layouts = list_layouts_clean(os.path.join(asset_base, 'layouts'), ['daily_', 'daily-', 'daily'])

    return render_template(
        'builder.html',
        product_id=product_id,
        orientation=orientation,
        rings=rings,
        tabs=tabs,
        weekly_layouts=weekly_layouts,
        daily_layouts=daily_layouts
    )

@main.route('/get_assets/<int:product_id>/<orientation>')
def get_assets(product_id, orientation):
    """Return daftar aset untuk product_id + orientation (dipakai AJAX builder)."""
    session['orientation'] = orientation  # simpan di session biar keingat
    asset_base = os.path.join('static', 'assets', str(product_id), orientation)

    rings = list_assets_clean(os.path.join(asset_base, 'rings'))
    tabs = list_assets_clean(os.path.join(asset_base, 'tabs'))
    weekly_layouts = list_layouts_clean(os.path.join(asset_base, 'layouts'), ['weekly_', 'weekly-', 'weekly'])
    daily_layouts = list_layouts_clean(os.path.join(asset_base, 'layouts'), ['daily_', 'daily-', 'daily'])

    return jsonify({
        'rings': rings,
        'tabs': tabs,
        'weekly_layouts': weekly_layouts,
        'daily_layouts': daily_layouts
    })

@main.route('/build', methods=['POST'])
def build():
    if not session.get('access_granted'):
        return jsonify({'error': 'Unauthorized'}), 401

    data = request.get_json()
    access_code = session.get('access_code')
    product_id = get_product_id_from_code(access_code)

    if not product_id:
        return jsonify({'error': 'Invalid product ID'}), 400

    orientation = data.get('orientation', 'portrait')
    session['orientation'] = orientation

    ring = data.get('ring', '')
    tab = data.get('tab', 'neutral')
    weekly = data.get('weekly_layout', 'horizontal')
    daily = data.get('daily_layout') or 'none'
    start_day = data.get('start_day', 'monday')

    filename = f"{product_id}-{orientation}-{ring}-{tab}-{weekly}-{daily}-{start_day}.pdf"
    output_path = os.path.join('static', 'pdfs', filename)
    os.makedirs('static/pdfs', exist_ok=True)

    generate_planner_pdf({
        'product_id': product_id,
        'orientation': orientation,
        'ring': ring,
        'tab': tab,
        'weekly_layout': weekly,
        'daily_layout': daily,
        'start_day': start_day
    }, output_path)

    # Generate PNG preview dari PDF
    preview_name = filename.replace('.pdf', '.png')
    preview_path = os.path.join('static', 'previews', preview_name)
    os.makedirs('static/previews', exist_ok=True)
    generate_preview(output_path, preview_path)

    # Update status kode akses + log download
    code_obj = AccessCode.query.filter_by(code=access_code).first()
    if code_obj and code_obj.status != 'used':
        code_obj.status = 'used'
        code_obj.used_at = datetime.utcnow()
        db.session.commit()

        log = DownloadLog(
            access_code=access_code,
            product_id=product_id,
            user_email="-"
        )
        db.session.add(log)
        db.session.commit()

    return jsonify({'filename': filename})

@main.route('/download/<filename>')
def download_file(filename):
    return send_from_directory('static/pdfs', filename, as_attachment=True)

@main.route('/preview')
def preview():
    if not session.get('access_granted'):
        flash("Silakan masukkan kode akses terlebih dahulu.")
        return redirect(url_for('main.access'))

    access_code = session.get('access_code')
    product_id = get_product_id_from_code(access_code)

    if not product_id:
        flash("Kode akses tidak valid.")
        return redirect(url_for('main.access'))

    orientation = session.get('orientation', 'portrait')
    ring = request.args.get('ring', '')
    tab = request.args.get('tab', '')
    weekly = request.args.get('weekly_layout', '')
    daily = request.args.get('daily_layout', '')
    start_day = request.args.get('start_day', '')

    data = {
        'product_id': product_id,
        'orientation': orientation,
        'ring': ring,
        'tab': tab,
        'weekly_layout': weekly,
        'daily_layout': daily,
        'start_day': start_day
    }

    return render_template('preview.html', data=data)
