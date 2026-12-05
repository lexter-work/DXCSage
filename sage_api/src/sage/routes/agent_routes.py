from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from sage.analysis_agents import ProfileError
from sage.deps import admin_user

router = APIRouter(prefix="/api")


class AgentIn(BaseModel):
    name: str = Field(max_length=60)
    provider: str
    model: str
    instructions: str = Field(default="", max_length=8000)
    max_tokens: int | None = None


class AgentState(BaseModel):
    disabled: bool


class Assignment(BaseModel):
    agent_id: int | None = None
    on_runs: bool = False
    on_schedules: bool = False


async def _guard(call):
    try:
        return await call
    except ProfileError as e:
        raise HTTPException(400, str(e))


def _workflow(svc, name):
    if name not in svc.workflows:
        raise HTTPException(404, "not_found")
    return svc.workflows[name]


@router.get("/agents")
async def list_agents(request: Request, admin: dict = Depends(admin_user)):
    return await request.app.state.services.profiles.items()


@router.get("/agents/models")
async def agent_models(request: Request, admin: dict = Depends(admin_user)):
    return await request.app.state.services.profiles.models()


@router.post("/agents")
async def create_agent(body: AgentIn, request: Request, admin: dict = Depends(admin_user)):
    profiles = request.app.state.services.profiles
    return await profiles.get(await _guard(profiles.save(None, body.model_dump(), admin["username"])))


@router.put("/agents/{agent_id}")
async def edit_agent(agent_id: int, body: AgentIn, request: Request, admin: dict = Depends(admin_user)):
    profiles = request.app.state.services.profiles
    return await profiles.get(await _guard(profiles.save(agent_id, body.model_dump(), admin["username"])))


@router.post("/agents/{agent_id}/state")
async def agent_state(agent_id: int, body: AgentState, request: Request, admin: dict = Depends(admin_user)):
    profiles = request.app.state.services.profiles
    await _guard(profiles.set_disabled(agent_id, body.disabled, admin["username"]))
    return await profiles.get(agent_id)


async def _assignment(svc, name, cls):
    return {**await svc.profiles.assignment(name), "advice": cls.analysis_advice, "tier": cls.analysis_tier, "schedulable": cls.schedulable}


@router.get("/workflows/{name}/agent")
async def get_assignment(name: str, request: Request, admin: dict = Depends(admin_user)):
    svc = request.app.state.services
    return await _assignment(svc, name, _workflow(svc, name))


@router.put("/workflows/{name}/agent")
async def set_assignment(name: str, body: Assignment, request: Request, admin: dict = Depends(admin_user)):
    svc = request.app.state.services
    cls = _workflow(svc, name)
    await _guard(svc.profiles.assign(name, body.agent_id, body.on_runs, body.on_schedules, admin["username"]))
    return await _assignment(svc, name, cls)
