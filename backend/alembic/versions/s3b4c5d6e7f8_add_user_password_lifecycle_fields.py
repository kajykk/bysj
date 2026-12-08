"""add user password lifecycle fields

为账号生命周期闭环增加：
- ``must_change_password``：管理员创建/重置的临时密码是否待修改；
- ``token_version``：JWT 版本，停用、角色调整、重置密码时递增以使旧 token 失效。

两列均有服务端默认值，存量用户升级后保持原行为（不强制改密、版本为 0）。
SQLite 与 PostgreSQL 均可通过 batch_alter_table 执行。

Revision ID: s3b4c5d6e7f8
Revises: r2a3b4c5d6e7
Create Date: 2026-12-06 00:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "s3b4c5d6e7f8"
down_revision: Union[str, None] = "r2a3b4c5d6e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(
            sa.Column(
                "must_change_password",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(
            sa.Column(
                "token_version",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("token_version")
        batch_op.drop_column("must_change_password")
