from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings

from app.ingestion.routes import router as ingestion_router
from app.api.events import router as events_router
from app.api.escalations import router as escalations_router
from app.api.costs import router as costs_router
from app.api.organizations import router as organizations_router
from app.api.policies import router as policies_router
from app.api.realtime import router as realtime_router
from app.api.alert_channels import router as alert_channels_router
from app.api.internal import router as internal_router
from app.api.judge import router as judge_router
from app.api.agents import router as agents_router
from app.api.members import router as members_router
from app.api.me import router as me_router
from app.api.audit import router as audit_router
from app.api.quality import router as quality_router
from app.api.killswitch import router as killswitch_router
from app.api.judge_usage import router as judge_usage_router
from app.api.strict_audit import router as strict_audit_router
from app.api.guardrails import router as guardrails_router
from app.api.decisions import router as decisions_router
from app.api.chat_approvers import router as chat_approvers_router
from app.api.interactions import router as interactions_router

app = FastAPI(title="Guardloop API")

ALLOWED_ORIGINS = [
    origin.strip()
    for origin in settings.cors_allowed_origins.split(",")
    if origin.strip()
]

# CORS only governs browsers. Agents calling the API from servers (n8n, the
# Python SDK) are not affected. Credentials are API keys in a header, not
# cookies, so credentialed cross-site requests aren't needed.
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.get("/health")
async def health():
    return {"status": "ok"}


app.include_router(organizations_router)
app.include_router(ingestion_router)
app.include_router(events_router)
app.include_router(escalations_router)
app.include_router(costs_router)
app.include_router(policies_router)
app.include_router(realtime_router)
app.include_router(alert_channels_router)
app.include_router(internal_router)
app.include_router(judge_router)
app.include_router(agents_router)
app.include_router(members_router)
app.include_router(me_router)
app.include_router(audit_router)
app.include_router(quality_router)
app.include_router(killswitch_router)
app.include_router(judge_usage_router)
app.include_router(strict_audit_router)
app.include_router(guardrails_router)
app.include_router(decisions_router)
app.include_router(chat_approvers_router)
app.include_router(interactions_router)