"""staff members and refund decisions

Revision ID: ab0f712c8f96
Revises: a45785d66c9f
Create Date: 2026-12-06 10:57:46.092375

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ab0f712c8f96'
down_revision: Union[str, Sequence[str], None] = 'a45785d66c9f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'staff_members',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('password_hash', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('email'),
    )

    # Staff changes to orders are logged, with who made them.
    op.add_column('order_events', sa.Column('staff_id', sa.Integer(), nullable=True))
    op.create_foreign_key(
        'order_events_staff_id_fkey', 'order_events', 'staff_members', ['staff_id'], ['id']
    )
    op.drop_constraint('ck_order_events_actor', 'order_events', type_='check')
    op.create_check_constraint(
        'ck_order_events_actor', 'order_events', "actor IN ('api', 'agent', 'staff')"
    )
    op.create_check_constraint(
        'ck_order_events_staff', 'order_events', "(actor = 'staff') = (staff_id IS NOT NULL)"
    )

    # Who decided a refund under review, and why. Existing refunds were decided by
    # the rules (approved) or are still pending, so they pass both checks.
    op.add_column('refunds', sa.Column('decided_by', sa.Integer(), nullable=True))
    op.add_column('refunds', sa.Column('decision_reason', sa.Text(), nullable=True))
    op.create_foreign_key(
        'refunds_decided_by_fkey', 'refunds', 'staff_members', ['decided_by'], ['id']
    )
    op.create_check_constraint(
        'ck_refunds_rejection_reason', 'refunds',
        "status <> 'rejected' OR decision_reason IS NOT NULL",
    )
    op.create_check_constraint(
        'ck_refunds_pending_undecided', 'refunds',
        "status <> 'pending_review' OR (decided_by IS NULL AND decided_at IS NULL)",
    )


def downgrade() -> None:
    """Downgrade schema."""
    connection = op.get_bind()
    decided = connection.scalar(sa.text(
        "SELECT count(*) FROM refunds WHERE decided_by IS NOT NULL"
    )) + connection.scalar(sa.text(
        "SELECT count(*) FROM order_events WHERE actor = 'staff'"
    ))
    if decided:
        raise RuntimeError(
            "Staff have decided refunds; downgrading would lose who decided them and why."
        )
    op.drop_constraint('ck_refunds_pending_undecided', 'refunds', type_='check')
    op.drop_constraint('ck_refunds_rejection_reason', 'refunds', type_='check')
    op.drop_constraint('refunds_decided_by_fkey', 'refunds', type_='foreignkey')
    op.drop_column('refunds', 'decision_reason')
    op.drop_column('refunds', 'decided_by')
    op.drop_constraint('ck_order_events_staff', 'order_events', type_='check')
    op.drop_constraint('ck_order_events_actor', 'order_events', type_='check')
    op.create_check_constraint(
        'ck_order_events_actor', 'order_events', "actor IN ('api', 'agent')"
    )
    op.drop_constraint('order_events_staff_id_fkey', 'order_events', type_='foreignkey')
    op.drop_column('order_events', 'staff_id')
    op.drop_table('staff_members')
