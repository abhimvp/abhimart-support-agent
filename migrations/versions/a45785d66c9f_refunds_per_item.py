"""refunds per item

A refund becomes a return request, and its items move to refund_items, each with
its own quantity, condition, amount and fee. Existing refunds are moved over as
one row per item of their order, with the fee worked out the same way as the code.

Revision ID: a45785d66c9f
Revises: bbdd78af1e33
Create Date: 2026-12-06 08:09:06.597206

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a45785d66c9f'
down_revision: Union[str, Sequence[str], None] = 'bbdd78af1e33'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'refund_items',
        sa.Column('refund_id', sa.Integer(), nullable=False),
        sa.Column('order_id', sa.Integer(), nullable=False),
        sa.Column('product_id', sa.Integer(), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('condition', sa.String(length=20), nullable=False),
        sa.Column('amount', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('restocking_fee', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.CheckConstraint('quantity > 0', name='ck_refund_items_quantity'),
        sa.CheckConstraint(
            "condition IN ('damaged', 'unopened', 'opened')",
            name='ck_refund_items_condition',
        ),
        sa.ForeignKeyConstraint(
            ['order_id', 'product_id'],
            ['order_items.order_id', 'order_items.product_id'],
        ),
        sa.ForeignKeyConstraint(['refund_id'], ['refunds.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('refund_id', 'order_id', 'product_id'),
    )
    op.create_index(
        'ix_refund_items_order_item', 'refund_items', ['order_id', 'product_id']
    )

    # Move existing refunds over before their order_id and condition are dropped.
    # Postgres rounds numeric halves away from zero, like ROUND_HALF_UP in the code.
    op.execute(
        """
        INSERT INTO refund_items
            (refund_id, order_id, product_id, quantity, condition, amount, restocking_fee)
        SELECT r.id, oi.order_id, oi.product_id, oi.quantity, r.condition,
               oi.unit_price * oi.quantity - fee.value, fee.value
        FROM refunds r
        JOIN order_items oi ON oi.order_id = r.order_id
        JOIN products p ON p.id = oi.product_id
        CROSS JOIN LATERAL (
            SELECT CASE
                WHEN r.condition = 'opened' AND p.category = 'electronics'
                THEN round(oi.unit_price * oi.quantity * 0.12, 2)
                ELSE 0
            END AS value
        ) fee
        """
    )

    # One active refund per order no longer fits: an order can have several
    # refunds for different items. The service now checks quantities instead.
    op.drop_index(
        'uq_refunds_one_active_per_order',
        table_name='refunds',
        postgresql_where=sa.text("status IN ('approved', 'pending_review')"),
    )
    op.drop_index(op.f('ix_refunds_order_id'), table_name='refunds')
    op.drop_constraint('ck_refunds_condition', 'refunds', type_='check')
    op.drop_constraint('refunds_order_id_fkey', 'refunds', type_='foreignkey')
    op.drop_column('refunds', 'order_id')
    op.drop_column('refunds', 'condition')
    op.create_index(op.f('ix_refunds_customer_id'), 'refunds', ['customer_id'])


def downgrade() -> None:
    """Downgrade schema. Only possible while every refund covers a single order."""
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM refund_items GROUP BY refund_id
                HAVING count(DISTINCT order_id) > 1 OR count(DISTINCT condition) > 1
            ) THEN
                RAISE EXCEPTION 'a refund covers several orders or conditions';
            END IF;
        END $$
        """
    )
    op.drop_index(op.f('ix_refunds_customer_id'), table_name='refunds')
    op.add_column('refunds', sa.Column('order_id', sa.Integer(), nullable=True))
    op.add_column('refunds', sa.Column('condition', sa.String(length=20), nullable=True))
    op.execute(
        """
        UPDATE refunds r
        SET order_id = i.order_id, condition = i.condition
        FROM (SELECT DISTINCT refund_id, order_id, condition FROM refund_items) i
        WHERE i.refund_id = r.id
        """
    )
    op.alter_column('refunds', 'order_id', nullable=False)
    op.alter_column('refunds', 'condition', nullable=False)
    op.create_foreign_key('refunds_order_id_fkey', 'refunds', 'orders', ['order_id'], ['id'])
    op.create_check_constraint(
        'ck_refunds_condition', 'refunds', "condition IN ('damaged', 'unopened', 'opened')"
    )
    op.create_index(op.f('ix_refunds_order_id'), 'refunds', ['order_id'])
    op.create_index(
        'uq_refunds_one_active_per_order',
        'refunds',
        ['order_id'],
        unique=True,
        postgresql_where=sa.text("status IN ('approved', 'pending_review')"),
    )
    op.drop_index('ix_refund_items_order_item', table_name='refund_items')
    op.drop_table('refund_items')
