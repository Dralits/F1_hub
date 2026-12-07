from flask import render_template
from app.features.f1_dataset import f1_dataset_bp


@f1_dataset_bp.route('/f1_dataset', methods=['GET'])
def index():
    return render_template('f1_dataset/index.html')
