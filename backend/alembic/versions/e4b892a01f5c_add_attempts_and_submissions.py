"""add attempts and submissions

Revision ID: e4b892a01f5c
Revises: 1394c2d94b22
Create Date: 2026-11-22 22:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e4b892a01f5c'
down_revision: Union[str, Sequence[str], None] = '1394c2d94b22'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create assessment_attempts table
    op.create_table(
        'assessment_attempts',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('assessment_id', sa.Uuid(), nullable=False),
        sa.Column('candidate_id', sa.Uuid(), nullable=False),
        sa.Column('status', sa.String(length=20), server_default='in_progress', nullable=False),
        sa.Column('score', sa.Integer(), server_default='0', nullable=False),
        sa.Column('total_points', sa.Integer(), server_default='0', nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint(
            "status IN ('in_progress', 'submitted', 'expired', 'abandoned')",
            name='ck_attempt_status',
        ),
        sa.CheckConstraint('score >= 0', name='ck_attempt_score_non_negative'),
        sa.ForeignKeyConstraint(['assessment_id'], ['assessments.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['candidate_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('assessment_id', 'candidate_id', name='uq_candidate_assessment_attempt'),
    )
    op.create_index('ix_attempts_assessment_id', 'assessment_attempts', ['assessment_id'], unique=False)
    op.create_index('ix_attempts_candidate_id', 'assessment_attempts', ['candidate_id'], unique=False)
    op.create_index('ix_attempts_status', 'assessment_attempts', ['status'], unique=False)

    # 2. Create submissions table
    op.create_table(
        'submissions',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('attempt_id', sa.Uuid(), nullable=False),
        sa.Column('challenge_id', sa.Uuid(), nullable=False),
        sa.Column('submitted_code', sa.Text(), nullable=False),
        sa.Column('language', sa.String(length=30), nullable=False),
        sa.Column('status', sa.String(length=30), server_default='pending', nullable=False),
        sa.Column('score', sa.Integer(), server_default='0', nullable=False),
        sa.Column('passed_test_cases', sa.Integer(), server_default='0', nullable=False),
        sa.Column('total_test_cases', sa.Integer(), server_default='0', nullable=False),
        sa.Column('runtime_ms', sa.Integer(), nullable=True),
        sa.Column('memory_kb', sa.Integer(), nullable=True),
        sa.Column('submitted_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'passed', 'failed', 'error', 'timeout')",
            name='ck_submission_status',
        ),
        sa.CheckConstraint('score >= 0', name='ck_submission_score_non_negative'),
        sa.CheckConstraint('passed_test_cases >= 0', name='ck_submission_passed_cases'),
        sa.CheckConstraint('total_test_cases >= 0', name='ck_submission_total_cases'),
        sa.ForeignKeyConstraint(['attempt_id'], ['assessment_attempts.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['challenge_id'], ['challenges.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_submissions_attempt_id', 'submissions', ['attempt_id'], unique=False)
    op.create_index('ix_submissions_challenge_id', 'submissions', ['challenge_id'], unique=False)
    op.create_index('ix_submissions_status', 'submissions', ['status'], unique=False)

    # 3. Create test_case_results table
    op.create_table(
        'test_case_results',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('submission_id', sa.Uuid(), nullable=False),
        sa.Column('test_case_id', sa.Uuid(), nullable=False),
        sa.Column('status', sa.String(length=20), server_default='pending', nullable=False),
        sa.Column('actual_output', sa.Text(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('execution_time_ms', sa.Integer(), nullable=True),
        sa.Column('is_hidden', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('points_awarded', sa.Integer(), server_default='0', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'passed', 'failed', 'error', 'timeout')",
            name='ck_result_status',
        ),
        sa.CheckConstraint('points_awarded >= 0', name='ck_result_points_non_negative'),
        sa.ForeignKeyConstraint(['submission_id'], ['submissions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['test_case_id'], ['test_cases.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_results_submission_id', 'test_case_results', ['submission_id'], unique=False)
    op.create_index('ix_results_test_case_id', 'test_case_results', ['test_case_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_results_test_case_id', table_name='test_case_results')
    op.drop_index('ix_results_submission_id', table_name='test_case_results')
    op.drop_table('test_case_results')

    op.drop_index('ix_submissions_status', table_name='submissions')
    op.drop_index('ix_submissions_challenge_id', table_name='submissions')
    op.drop_index('ix_submissions_attempt_id', table_name='submissions')
    op.drop_table('submissions')

    op.drop_index('ix_attempts_status', table_name='assessment_attempts')
    op.drop_index('ix_attempts_candidate_id', table_name='assessment_attempts')
    op.drop_index('ix_attempts_assessment_id', table_name='assessment_attempts')
    op.drop_table('assessment_attempts')
