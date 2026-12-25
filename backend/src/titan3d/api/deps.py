"""FastAPI dependencies that hand controllers to route functions."""

from typing import Annotated

from fastapi import Query, Depends, Request

from titan3d.config import Settings
from titan3d.api.auth import bearer_token
from titan3d.db.tokens import TokenRecord, TokenRepository
from titan3d.api.errors import Unauthorized
from titan3d.api.controllers.dem_controller import DemController
from titan3d.api.controllers.lahar_controller import LaharController
from titan3d.api.controllers.system_controller import SystemController
from titan3d.api.controllers.scenario_controller import ScenarioController
from titan3d.api.controllers.simulation_controller import SimulationController


def get_settings(request: Request) -> Settings:
    """Settings of the running app."""
    return request.app.state.settings


def get_dems(request: Request) -> DemController:
    """DEM controller."""
    return request.app.state.dems


def get_simulations(request: Request) -> SimulationController:
    """Simulation controller."""
    return request.app.state.simulations


def get_lahars(request: Request) -> LaharController:
    """Lahar controller."""
    return request.app.state.lahars


def get_system(request: Request) -> SystemController:
    """System health controller."""
    return request.app.state.system


def get_scenarios(request: Request) -> ScenarioController:
    """Scenario controller."""
    return request.app.state.scenarios


def get_tokens(request: Request) -> TokenRepository:
    """Access tokens."""
    return request.app.state.tokens


def current_token(request: Request) -> TokenRecord:
    """The valid token of this request."""
    secret = bearer_token(request)
    token = get_tokens(request).authenticate(secret) if secret else None
    if token is None:
        raise Unauthorized("Send a valid token to use this address.")
    return token


SettingsDep = Annotated[Settings, Depends(get_settings)]
DemsDep = Annotated[DemController, Depends(get_dems)]
SimulationsDep = Annotated[SimulationController, Depends(get_simulations)]
LaharsDep = Annotated[LaharController, Depends(get_lahars)]
ScenariosDep = Annotated[ScenarioController, Depends(get_scenarios)]
TokensDep = Annotated[TokenRepository, Depends(get_tokens)]
CurrentTokenDep = Annotated[TokenRecord, Depends(current_token)]
SystemDep = Annotated[SystemController, Depends(get_system)]

ExternalRef = Annotated[
    str | None,
    Query(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._-]+$",
        description="Your own ID for this run, accepted once. Sending the same request "
        "with the same ID again returns the existing run, so retries are safe",
    ),
]
