from fastapi import APIRouter

from app.api.v1.endpoints import (
    assessments,
    auth,
    candidate_assessments,
    candidate_debug,
    challenges,
    execution,
    health,
)


# Create the central API router
api_router = APIRouter()


# Register health-related endpoints
api_router.include_router(health.router)

# Register authentication-related endpoints
api_router.include_router(auth.router, prefix="/auth", tags=["Authentication"])

# Register assessment management endpoints
api_router.include_router(assessments.router, prefix="/assessments", tags=["Assessments"])

# Register challenge management endpoints
api_router.include_router(challenges.router, prefix="/challenges", tags=["Challenges"])

# Register candidate assessment & submission endpoints
api_router.include_router(candidate_assessments.router, prefix="/candidate", tags=["Candidate Assessments"])

# Register candidate code execution endpoint
api_router.include_router(execution.router, prefix="/candidate", tags=["Candidate Code Execution"])

# Register candidate guided AI debugging endpoints
api_router.include_router(candidate_debug.router, prefix="/candidate", tags=["Candidate Guided AI Debugging"])
