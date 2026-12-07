from flask_wtf import FlaskForm
from wtforms import SubmitField


class F1DatasetForm(FlaskForm):
    submit = SubmitField('Save f1_dataset')
