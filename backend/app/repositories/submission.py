import uuid

from sqlalchemy.orm import Session, selectinload

from app.models.assessment_attempt import AssessmentAttempt
from app.models.submission import Submission


class SubmissionRepository:

    @staticmethod
    def create_attempt(db: Session, attempt: AssessmentAttempt) -> AssessmentAttempt:
        db.add(attempt)
        db.flush()
        return attempt

    @staticmethod
    def get_attempt(
        db: Session,
        assessment_id: uuid.UUID,
        candidate_id: uuid.UUID,
    ) -> AssessmentAttempt | None:
        return (
            db.query(AssessmentAttempt)
            .filter(
                AssessmentAttempt.assessment_id == assessment_id,
                AssessmentAttempt.candidate_id == candidate_id,
            )
            .first()
        )

    @staticmethod
    def get_attempt_by_id(
        db: Session,
        attempt_id: uuid.UUID,
    ) -> AssessmentAttempt | None:
        return (
            db.query(AssessmentAttempt)
            .filter(AssessmentAttempt.id == attempt_id)
            .first()
        )

    @staticmethod
    def list_attempts_by_assessment(
        db: Session,
        assessment_id: uuid.UUID,
    ) -> list[AssessmentAttempt]:
        return (
            db.query(AssessmentAttempt)
            .options(selectinload(AssessmentAttempt.candidate))
            .filter(AssessmentAttempt.assessment_id == assessment_id)
            .order_by(AssessmentAttempt.started_at.desc())
            .all()
        )

    @staticmethod
    def get_submission(
        db: Session,
        attempt_id: uuid.UUID,
        challenge_id: uuid.UUID,
    ) -> Submission | None:
        return (
            db.query(Submission)
            .filter(
                Submission.attempt_id == attempt_id,
                Submission.challenge_id == challenge_id,
            )
            .first()
        )

    @staticmethod
    def save_submission(db: Session, submission: Submission) -> Submission:
        db.add(submission)
        db.flush()
        return submission
