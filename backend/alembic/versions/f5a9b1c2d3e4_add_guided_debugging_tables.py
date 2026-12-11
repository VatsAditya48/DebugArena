"""add guided debugging tables

Revision ID: f5a9b1c2d3e4
Revises: e4b892a01f5c
Create Date: 2026-11-23 12:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f5a9b1c2d3e4'
down_revision: Union[str, Sequence[str], None] = 'e4b892a01f5c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add mode column to assessments table
    op.add_column(
        'assessments',
        sa.Column('mode', sa.String(length=30), server_default='standard', nullable=False),
    )
    op.create_check_constraint(
        'ck_assessment_mode',
        'assessments',
        "mode IN ('standard', 'guided_debugging')",
    )

    # 2. Create debug_challenge_configs table
    op.create_table(
        'debug_challenge_configs',
        sa.Column('challenge_id', sa.Uuid(), nullable=False),
        sa.Column('bug_category', sa.String(length=50), server_default='general', nullable=False),
        sa.Column('bug_description', sa.Text(), nullable=False),
        sa.Column('max_ai_requests', sa.Integer(), server_default='10', nullable=False),
        sa.Column('max_total_tokens', sa.Integer(), server_default='2500', nullable=False),
        sa.Column('max_output_tokens', sa.Integer(), server_default='200', nullable=False),
        sa.Column('max_context_bytes', sa.Integer(), server_default='8192', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['challenge_id'], ['challenges.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('challenge_id'),
        sa.CheckConstraint('max_ai_requests >= 1', name='ck_debug_config_max_requests'),
        sa.CheckConstraint('max_total_tokens >= 100', name='ck_debug_config_max_tokens'),
        sa.CheckConstraint('max_output_tokens >= 50', name='ck_debug_config_max_output_tokens'),
        sa.CheckConstraint('max_context_bytes >= 1024', name='ck_debug_config_max_context_bytes'),
    )

    # 3. Create debug_sessions table
    op.create_table(
        'debug_sessions',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('attempt_id', sa.Uuid(), nullable=False),
        sa.Column('challenge_id', sa.Uuid(), nullable=False),
        sa.Column('candidate_id', sa.Uuid(), nullable=False),
        sa.Column('status', sa.String(length=30), server_default='active', nullable=False),
        sa.Column('ai_requests_used', sa.Integer(), server_default='0', nullable=False),
        sa.Column('in_flight_requests', sa.Integer(), server_default='0', nullable=False),
        sa.Column('budget_reserved_tokens', sa.Integer(), server_default='0', nullable=False),
        sa.Column('prompt_tokens_used', sa.Integer(), server_default='0', nullable=False),
        sa.Column('completion_tokens_used', sa.Integer(), server_default='0', nullable=False),
        sa.Column('total_tokens_used', sa.Integer(), server_default='0', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['attempt_id'], ['assessment_attempts.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['challenge_id'], ['challenges.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['candidate_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('attempt_id', 'challenge_id', name='uq_debug_session_attempt_challenge'),
        sa.CheckConstraint("status IN ('active', 'budget_exhausted', 'abandoned', 'completed')", name='ck_debug_session_status'),
        sa.CheckConstraint('ai_requests_used >= 0', name='ck_debug_session_ai_requests'),
        sa.CheckConstraint('in_flight_requests >= 0 AND in_flight_requests <= 1', name='ck_debug_session_in_flight'),
        sa.CheckConstraint('budget_reserved_tokens >= 0', name='ck_debug_session_reserved_tokens'),
        sa.CheckConstraint('total_tokens_used >= 0', name='ck_debug_session_total_tokens'),
    )
    op.create_index('ix_debug_sessions_attempt_id', 'debug_sessions', ['attempt_id'], unique=False)
    op.create_index('ix_debug_sessions_challenge_id', 'debug_sessions', ['challenge_id'], unique=False)
    op.create_index('ix_debug_sessions_candidate_id', 'debug_sessions', ['candidate_id'], unique=False)
    op.create_index('ix_debug_sessions_status', 'debug_sessions', ['status'], unique=False)

    # 4. Create debug_ai_interactions table
    op.create_table(
        'debug_ai_interactions',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('session_id', sa.Uuid(), nullable=False),
        sa.Column('request_index', sa.Integer(), nullable=False),
        sa.Column('request_status', sa.String(length=30), server_default='pending', nullable=False),
        sa.Column('candidate_message', sa.Text(), nullable=False),
        sa.Column('code_context', sa.Text(), nullable=False),
        sa.Column('error_context', sa.Text(), nullable=True),
        sa.Column('ai_response', sa.Text(), nullable=True),
        sa.Column('raw_ai_response', sa.Text(), nullable=True),
        sa.Column('model_id', sa.String(length=50), nullable=True),
        sa.Column('prompt_version', sa.String(length=30), nullable=True),
        sa.Column('provider_request_id', sa.String(length=100), nullable=True),
        sa.Column('prompt_tokens', sa.Integer(), server_default='0', nullable=False),
        sa.Column('completion_tokens', sa.Integer(), server_default='0', nullable=False),
        sa.Column('total_tokens', sa.Integer(), server_default='0', nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('leakage_detected', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('idempotency_key', sa.String(length=64), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['session_id'], ['debug_sessions.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('session_id', 'request_index', name='uq_debug_interaction_session_index'),
        sa.CheckConstraint("request_status IN ('pending', 'success', 'filtered_leakage', 'provider_error', 'upstream_timeout', 'settlement_failed', 'outcome_unknown')", name='ck_debug_interaction_status'),
        sa.CheckConstraint('request_index >= 1', name='ck_debug_interaction_index_pos'),
        sa.CheckConstraint('prompt_tokens >= 0', name='ck_debug_interaction_prompt_tokens'),
        sa.CheckConstraint('completion_tokens >= 0', name='ck_debug_interaction_completion_tokens'),
        sa.CheckConstraint('total_tokens >= 0', name='ck_debug_interaction_total_tokens'),
    )
    op.create_index('ix_debug_interactions_session_id', 'debug_ai_interactions', ['session_id'], unique=False)
    op.create_index('ix_debug_interactions_session_idempotency', 'debug_ai_interactions', ['session_id', 'idempotency_key'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_debug_interactions_session_idempotency', table_name='debug_ai_interactions')
    op.drop_index('ix_debug_interactions_session_id', table_name='debug_ai_interactions')
    op.drop_table('debug_ai_interactions')

    op.drop_index('ix_debug_sessions_status', table_name='debug_sessions')
    op.drop_index('ix_debug_sessions_candidate_id', table_name='debug_sessions')
    op.drop_index('ix_debug_sessions_challenge_id', table_name='debug_sessions')
    op.drop_index('ix_debug_sessions_attempt_id', table_name='debug_sessions')
    op.drop_table('debug_sessions')

    op.drop_table('debug_challenge_configs')

    op.drop_constraint('ck_assessment_mode', 'assessments', type_='check')
    op.drop_column('assessments', 'mode')
