"""two factor authentication

Revision ID: 006
Revises: 005
Create Date: 2026-12-10 18:00:00.000000

Adds TOTP two-factor authentication: the secret, whether it is active and the
last time step accepted on ``user``, and the hashed single-use recovery codes.

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "006"
down_revision = "005"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("user") as batch_op:
        batch_op.add_column(sa.Column("two_factor_secret", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("two_factor_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("two_factor_last_counter", sa.BigInteger(), nullable=True))

    op.create_table(
        "two_factor_recovery_code",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_two_factor_recovery_code_user_id", "two_factor_recovery_code", ["user_id"], unique=False)


def downgrade():
    op.drop_index("ix_two_factor_recovery_code_user_id", table_name="two_factor_recovery_code")
    op.drop_table("two_factor_recovery_code")
    with op.batch_alter_table("user") as batch_op:
        batch_op.drop_column("two_factor_last_counter")
        batch_op.drop_column("two_factor_enabled")
        batch_op.drop_column("two_factor_secret")
