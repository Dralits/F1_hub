"""polymorphic base dataset and uvl dataset

Revision ID: 002
Revises: 001
Create Date: 2026-12-02 20:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "002"
down_revision = "001"
branch_labels = None
depends_on = None


def _get_fk_name(bind, table_name: str, referred_table: str) -> str | None:
    inspector = sa.inspect(bind)
    for fk in inspector.get_foreign_keys(table_name):
        if fk.get("referred_table") == referred_table:
            return fk.get("name")
    return None


def upgrade():
    bind = op.get_bind()

    # 1. Add polymorphic discriminator to data_set
    op.add_column(
        "data_set",
        sa.Column("dataset_type", sa.String(length=50), nullable=True, server_default="uvl"),
    )
    op.execute("UPDATE data_set SET dataset_type = 'uvl' WHERE dataset_type IS NULL")
    with op.batch_alter_table("data_set") as batch_op:
        batch_op.alter_column(
            "dataset_type",
            existing_type=sa.String(length=50),
            nullable=False,
            server_default="uvl",
        )

    # 2. Create joined child table uvl_dataset and backfill existing datasets
    op.create_table(
        "uvl_dataset",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["id"], ["data_set.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute("INSERT INTO uvl_dataset (id) SELECT id FROM data_set")

    # 3. Point feature_model.data_set_id to uvl_dataset.id
    old_fm_fk = _get_fk_name(bind, "feature_model", "data_set")
    with op.batch_alter_table("feature_model") as batch_op:
        if old_fm_fk:
            batch_op.drop_constraint(old_fm_fk, type_="foreignkey")
        batch_op.create_foreign_key(
            "fk_feature_model_uvl_dataset",
            "uvl_dataset",
            ["data_set_id"],
            ["id"],
        )

    # 4. Link file (Hubfile) directly to data_set and make feature_model_id optional
    op.add_column("file", sa.Column("data_set_id", sa.Integer(), nullable=True))
    op.execute("""
        UPDATE file
        JOIN feature_model ON file.feature_model_id = feature_model.id
        SET file.data_set_id = feature_model.data_set_id
        """)
    with op.batch_alter_table("file") as batch_op:
        batch_op.alter_column("data_set_id", existing_type=sa.Integer(), nullable=False)
        batch_op.alter_column("feature_model_id", existing_type=sa.Integer(), nullable=True)
        batch_op.create_foreign_key(
            "fk_file_data_set",
            "data_set",
            ["data_set_id"],
            ["id"],
        )


def downgrade():
    bind = op.get_bind()

    # 1. Remove direct file -> data_set relation and restore NOT NULL on feature_model_id
    file_ds_fk = _get_fk_name(bind, "file", "data_set")
    with op.batch_alter_table("file") as batch_op:
        if file_ds_fk:
            batch_op.drop_constraint(file_ds_fk, type_="foreignkey")
        batch_op.alter_column("feature_model_id", existing_type=sa.Integer(), nullable=False)
        batch_op.drop_column("data_set_id")

    # 2. Restore feature_model.data_set_id -> data_set.id
    fm_uvl_fk = _get_fk_name(bind, "feature_model", "uvl_dataset")
    with op.batch_alter_table("feature_model") as batch_op:
        if fm_uvl_fk:
            batch_op.drop_constraint(fm_uvl_fk, type_="foreignkey")
        batch_op.create_foreign_key(
            "fk_feature_model_data_set",
            "data_set",
            ["data_set_id"],
            ["id"],
        )

    # 3. Drop uvl_dataset and discriminator column
    op.drop_table("uvl_dataset")
    with op.batch_alter_table("data_set") as batch_op:
        batch_op.drop_column("dataset_type")
