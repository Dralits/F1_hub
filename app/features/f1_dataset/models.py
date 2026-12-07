from app import db


class F1Dataset(db.Model):
    id = db.Column(db.Integer, primary_key=True)

    def __repr__(self):
        return f'F1Dataset<{self.id}>'
