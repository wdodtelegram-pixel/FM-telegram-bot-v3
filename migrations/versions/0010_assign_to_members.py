"""assign items to bot members (so end users can be assigned)

Revision ID: 0010
Revises: 0009

Until now an item could only be assigned to a web `users` row, which only master
control have. Assignment now points at `bot_members`, so any approved member,
including a Telegram-only end user, can be assigned.

* defects.assigned_member_id and maintenance_jobs.assigned_member_id: new.
  Backfilled from the old assigned_technician_id through bot_members.user_id.
  The old column is kept (the BMS web app shares this database) and is kept in
  step by core/services/assignment_service.py.
* bot_notification_log.member_id: who was alerted. user_id becomes optional and
  the uniqueness is (kind, ref_id, member_id). Existing assignments are marked as
  already announced so nobody is messaged on upgrade.
"""
from alembic import op
import sqlalchemy as sa

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def _cols(table):
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade():
    for table in ('defects', 'maintenance_jobs'):
        if 'assigned_member_id' not in _cols(table):
            op.add_column(table, sa.Column('assigned_member_id', sa.Integer(),
                                           sa.ForeignKey('bot_members.id'), nullable=True))
            op.create_index(f'ix_{table}_assigned_member_id', table, ['assigned_member_id'])
        op.execute(
            f"UPDATE {table} t SET assigned_member_id = "
            "(SELECT m.id FROM bot_members m WHERE m.user_id = t.assigned_technician_id ORDER BY m.id LIMIT 1) "
            "WHERE t.assigned_technician_id IS NOT NULL AND t.assigned_member_id IS NULL")

    if 'member_id' not in _cols('bot_notification_log'):
        op.add_column('bot_notification_log', sa.Column('member_id', sa.Integer(), nullable=True))
        op.execute("UPDATE bot_notification_log l SET member_id = "
                   "(SELECT m.id FROM bot_members m WHERE m.user_id = l.user_id ORDER BY m.id LIMIT 1)")
        op.alter_column('bot_notification_log', 'user_id', existing_type=sa.Integer(), nullable=True)
        op.drop_constraint('uq_bot_notification', 'bot_notification_log', type_='unique')
        op.create_unique_constraint('uq_bot_notification_member', 'bot_notification_log',
                                    ['kind', 'ref_id', 'member_id'])

    # Do not announce assignments that already existed.
    for kind, table in (('defect', 'defects'), ('job', 'maintenance_jobs')):
        op.execute(
            "INSERT INTO bot_notification_log (kind, ref_id, user_id, member_id, attempts, delivered_at, "
            "last_error, created_at) "
            f"SELECT '{kind}', t.id, NULL, t.assigned_member_id, 0, now(), 'baseline', now() FROM {table} t "
            "WHERE t.assigned_member_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM bot_notification_log l "
            f"WHERE l.kind = '{kind}' AND l.ref_id = t.id AND l.member_id = t.assigned_member_id)")


def downgrade():
    op.drop_constraint('uq_bot_notification_member', 'bot_notification_log', type_='unique')
    op.create_unique_constraint('uq_bot_notification', 'bot_notification_log', ['kind', 'ref_id', 'user_id'])
    op.drop_column('bot_notification_log', 'member_id')
    for table in ('maintenance_jobs', 'defects'):
        op.drop_index(f'ix_{table}_assigned_member_id', table_name=table)
        op.drop_column(table, 'assigned_member_id')
